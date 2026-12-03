import sqlite3

from config import PASTA_AUTOTUBE_DATA


ARQUIVO_BANCO = (
    PASTA_AUTOTUBE_DATA
    / "autotube.db"
)


def conectar_banco():
    """
    Abre conexão com o banco SQLite
    do AutoTube.
    """

    PASTA_AUTOTUBE_DATA.mkdir(
        parents=True,
        exist_ok=True,
    )

    conexao = sqlite3.connect(
        ARQUIVO_BANCO
    )

    conexao.row_factory = (
        sqlite3.Row
    )

    conexao.execute(
        "PRAGMA foreign_keys = ON;"
    )

    return conexao


def obter_colunas_tabela(
    conexao,
    nome_tabela,
):
    """
    Retorna os nomes das colunas
    existentes em uma tabela.
    """

    cursor = conexao.execute(
        f"""
        PRAGMA table_info(
            {nome_tabela}
        );
        """
    )

    return {
        linha["name"]
        for linha in cursor.fetchall()
    }


def garantir_coluna(
    conexao,
    nome_tabela,
    nome_coluna,
    definicao,
):
    """
    Adiciona uma coluna somente
    se ela ainda não existir.

    Permite evoluir o banco existente
    sem apagar os dados atuais.
    """

    colunas = obter_colunas_tabela(
        conexao,
        nome_tabela,
    )

    if nome_coluna in colunas:
        return False

    conexao.execute(
        f"""
        ALTER TABLE {nome_tabela}
        ADD COLUMN {nome_coluna}
        {definicao};
        """
    )

    return True


def migrar_idempotencia_solicitacao_publicacao(
    conexao,
):
    """Cria o registro transacional de idempotência quando ausente."""

    conexao.execute(
        """
        CREATE TABLE IF NOT EXISTS idempotencia_solicitacao_publicacao (
            chave TEXT PRIMARY KEY,
            identidade_solicitacao TEXT NOT NULL,
            resultado_criacao TEXT NOT NULL,
            publicacao_id TEXT NOT NULL UNIQUE,
            data_criacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY (
                publicacao_id
            )
            REFERENCES publicacoes (
                id
            )
            ON DELETE RESTRICT
        );
        """
    )


def migrar_autorizacao_supervisionada_publicacao(
    conexao,
):
    """Cria a auditoria de autorizações consumidas quando ausente."""

    conexao.execute(
        """
        CREATE TABLE IF NOT EXISTS autorizacoes_publicacao_consumidas (
            autorizacao_id TEXT PRIMARY KEY,
            publicacao_id TEXT NOT NULL UNIQUE,
            emissor_id TEXT NOT NULL,
            autorizador_id TEXT NOT NULL,
            confirmado_em TEXT NOT NULL,
            expira_em TEXT NOT NULL,
            conteudo_id TEXT NOT NULL,
            canal_id TEXT,
            plataforma TEXT NOT NULL,
            privacidade TEXT NOT NULL,
            prioridade INTEGER NOT NULL,
            agendado_para TEXT,
            snapshot_fingerprint TEXT NOT NULL,
            consumida_em TEXT NOT NULL,

            FOREIGN KEY (
                publicacao_id
            )
            REFERENCES publicacoes (
                id
            )
            ON DELETE RESTRICT
        );
        """
    )


def migrar_bloqueio_execucao_supervisionada(conexao):
    """Cria o bloqueio durável de solicitações supervisionadas."""

    conexao.execute(
        """
        CREATE TABLE IF NOT EXISTS solicitacoes_publicacao_supervisionadas (
            publicacao_id TEXT PRIMARY KEY,
            chave_idempotencia TEXT NOT NULL UNIQUE,
            execucao_bloqueada INTEGER NOT NULL DEFAULT 1
                CHECK (execucao_bloqueada = 1),
            data_criacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (publicacao_id) REFERENCES publicacoes (id)
                ON DELETE RESTRICT,
            FOREIGN KEY (chave_idempotencia)
                REFERENCES idempotencia_solicitacao_publicacao (chave)
                ON DELETE RESTRICT
        );
        """
    )
    conexao.execute(
        """
        INSERT OR IGNORE INTO solicitacoes_publicacao_supervisionadas (
            publicacao_id, chave_idempotencia, execucao_bloqueada
        )
        SELECT
            autorizacoes_publicacao_consumidas.publicacao_id,
            idempotencia_solicitacao_publicacao.chave,
            1
        FROM autorizacoes_publicacao_consumidas
        INNER JOIN idempotencia_solicitacao_publicacao
            ON idempotencia_solicitacao_publicacao.publicacao_id =
               autorizacoes_publicacao_consumidas.publicacao_id;
        """
    )


def migrar_ingestao_local(conexao):
    """Extensão aditiva, opt-in, dentro da transação de ingestão integrada."""
    conexao.execute(
        """
        CREATE TABLE IF NOT EXISTS ingestoes_locais (
            intent_id TEXT PRIMARY KEY,
            video_id TEXT NOT NULL,
            video_revision INTEGER NOT NULL CHECK (video_revision > 0),
            intent_revision INTEGER NOT NULL CHECK (intent_revision > 0),
            projeto_id TEXT NOT NULL REFERENCES projetos(id) ON DELETE RESTRICT,
            conteudo_id TEXT NOT NULL UNIQUE REFERENCES conteudos(id) ON DELETE RESTRICT,
            fingerprint TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            registro_fingerprint TEXT NOT NULL,
            resultado_json TEXT NOT NULL,
            media_sha256 TEXT NOT NULL,
            media_root_id TEXT NOT NULL,
            media_relative_path TEXT NOT NULL,
            data_criacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    conexao.execute(
        "CREATE INDEX IF NOT EXISTS idx_ingestoes_video ON ingestoes_locais(video_id)"
    )
    conexao.execute(
        "CREATE INDEX IF NOT EXISTS idx_ingestoes_hash ON ingestoes_locais(media_sha256)"
    )
    conexao.execute(
        "CREATE INDEX IF NOT EXISTS idx_ingestoes_local ON ingestoes_locais(media_root_id, media_relative_path)"
    )


def migrar_revisoes_ingestao_local(conexao):
    """Histórico append-only; não altera o ledger de ingestão v1."""
    conexao.execute('''CREATE TABLE IF NOT EXISTS revisoes_ingestao_local (
        update_id TEXT PRIMARY KEY,
        intent_id TEXT NOT NULL REFERENCES ingestoes_locais(intent_id) ON DELETE RESTRICT,
        intent_revision INTEGER NOT NULL,
        request_fingerprint TEXT NOT NULL,
        request_json TEXT NOT NULL,
        resultado_json TEXT NOT NULL,
        registro_fingerprint TEXT NOT NULL,
        data_criacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(intent_id, intent_revision))''')


def atualizar_schema_existente(
    conexao,
):
    """
    Executa pequenas migrações necessárias
    para bancos já existentes.

    V1.2:
    adiciona informações da thumbnail
    aos metadados do conteúdo.
    """

    garantir_coluna(
        conexao=conexao,
        nome_tabela="metadados",
        nome_coluna="thumbnail_drive_id",
        definicao="TEXT",
    )

    garantir_coluna(
        conexao=conexao,
        nome_tabela="metadados",
        nome_coluna="thumbnail_nome_arquivo",
        definicao="TEXT",
    )

    migrar_idempotencia_solicitacao_publicacao(
        conexao
    )

    migrar_autorizacao_supervisionada_publicacao(
        conexao
    )

    migrar_bloqueio_execucao_supervisionada(
        conexao
    )


def criar_schema():
    """
    Cria o schema do AutoTube V1.2.

    O banco existe paralelamente
    aos arquivos JSON durante
    a fase de migração.

    Cada conteúdo possui um ID global
    independente do ID legado usado
    atualmente pelo AutoTube.

    Também atualiza bancos existentes
    sem apagar os dados atuais.
    """

    conexao = conectar_banco()

    try:
        cursor = conexao.cursor()

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS projetos (
                id TEXT PRIMARY KEY,
                nome TEXT NOT NULL,
                slug TEXT,
                descricao TEXT,
                ativo INTEGER NOT NULL DEFAULT 1,
                data_criacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                data_atualizacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS conteudos (
                id TEXT PRIMARY KEY,
                projeto_id TEXT NOT NULL,
                id_legado TEXT,
                tipo TEXT,
                nome_arquivo TEXT,
                origem TEXT,
                conteudo_pai_id TEXT,
                drive_file_id TEXT,
                status TEXT NOT NULL DEFAULT 'PENDENTE',
                data_criacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                data_atualizacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

                UNIQUE (
                    projeto_id,
                    id_legado
                ),

                FOREIGN KEY (
                    projeto_id
                )
                REFERENCES projetos (
                    id
                ),

                FOREIGN KEY (
                    conteudo_pai_id
                )
                REFERENCES conteudos (
                    id
                )
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS metadados (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conteudo_id TEXT NOT NULL UNIQUE,
                titulo TEXT,
                descricao TEXT,
                hashtags TEXT,
                playlist_id TEXT,
                playlist_nome TEXT,
                idioma TEXT,
                categoria TEXT,
                thumbnail_drive_id TEXT,
                thumbnail_nome_arquivo TEXT,
                data_criacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                data_atualizacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (
                    conteudo_id
                )
                REFERENCES conteudos (
                    id
                )
                ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS publicacoes (
                id TEXT PRIMARY KEY,
                conteudo_id TEXT NOT NULL,
                plataforma TEXT NOT NULL,
                canal_id TEXT,
                privacidade TEXT,
                status TEXT NOT NULL DEFAULT 'AGUARDANDO',
                external_id TEXT,
                url TEXT,
                data_inicio TEXT,
                data_conclusao TEXT,
                data_criacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                data_atualizacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (
                    conteudo_id
                )
                REFERENCES conteudos (
                    id
                )
                ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS fila_publicacao (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                publicacao_id TEXT NOT NULL UNIQUE,
                prioridade INTEGER NOT NULL DEFAULT 100,
                status TEXT NOT NULL DEFAULT 'AGUARDANDO',
                tentativas INTEGER NOT NULL DEFAULT 0,
                max_tentativas INTEGER NOT NULL DEFAULT 3,
                agendado_para TEXT,
                iniciado_em TEXT,
                finalizado_em TEXT,
                ultimo_erro TEXT,
                data_criacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                data_atualizacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (
                    publicacao_id
                )
                REFERENCES publicacoes (
                    id
                )
                ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS etapas_publicacao (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                publicacao_id TEXT NOT NULL,
                etapa TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'AGUARDANDO',
                obrigatoria INTEGER NOT NULL DEFAULT 1,
                tentativas INTEGER NOT NULL DEFAULT 0,
                ultimo_erro TEXT,
                data_inicio TEXT,
                data_conclusao TEXT,
                data_atualizacao TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

                UNIQUE (
                    publicacao_id,
                    etapa
                ),

                FOREIGN KEY (
                    publicacao_id
                )
                REFERENCES publicacoes (
                    id
                )
                ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS historico_publicacao (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                publicacao_id TEXT NOT NULL,
                etapa TEXT,
                status TEXT,
                mensagem TEXT,
                detalhes TEXT,
                data_evento TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (
                    publicacao_id
                )
                REFERENCES publicacoes (
                    id
                )
                ON DELETE CASCADE
            );
            """
        )

        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS
            idx_conteudos_projeto
            ON conteudos (
                projeto_id
            );
            """
        )

        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS
            idx_conteudos_status
            ON conteudos (
                status
            );
            """
        )

        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS
            idx_conteudos_projeto_legado
            ON conteudos (
                projeto_id,
                id_legado
            );
            """
        )

        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS
            idx_publicacoes_conteudo
            ON publicacoes (
                conteudo_id
            );
            """
        )

        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS
            idx_publicacoes_status
            ON publicacoes (
                status
            );
            """
        )

        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS
            idx_fila_status_prioridade
            ON fila_publicacao (
                status,
                prioridade
            );
            """
        )

        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS
            idx_historico_publicacao
            ON historico_publicacao (
                publicacao_id,
                data_evento
            );
            """
        )

        atualizar_schema_existente(
            conexao
        )

        conexao.commit()

    finally:
        conexao.close()


def listar_tabelas():
    """
    Retorna as tabelas existentes
    no banco.
    """

    conexao = conectar_banco()

    try:
        cursor = conexao.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type = 'table'
            ORDER BY name;
            """
        )

        return [
            linha["name"]
            for linha in cursor.fetchall()
        ]

    finally:
        conexao.close()