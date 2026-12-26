"""Banco de dados do Aurimetrics (SQLite).

Guarda empresas, usuários (com papel: dono, membro ou leitor),
convites, sessões, histórico de relatórios, tokens de recuperação de
senha e o agendamento de relatório por e-mail. Cada empresa é um
espaço isolado: toda consulta filtra por empresa_id, então uma
empresa nunca enxerga os dados da outra.

Tokens de convite e de recuperação são guardados só como resumo
(hash), têm expiração e valem uma única vez.

A planilha original não é gravada — o histórico guarda apenas o
resultado já calculado do dashboard (indicadores, gráficos, tabela,
comparação e alertas), o que basta para reabrir o relatório depois.

O caminho do arquivo vem da variável AURIMETRICS_BANCO; sem ela, usa
dados/aurimetrics.db ao lado do backend. No Docker, um volume guarda
essa pasta para os dados sobreviverem à troca do container.
"""

import hashlib
import json
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

_DIRETORIO = os.path.dirname(os.path.abspath(__file__))
CAMINHO_PADRAO = os.path.join(_DIRETORIO, "dados", "aurimetrics.db")

SESSAO_DIAS = 7
# Sessão parada por muito tempo pede login de novo, mesmo dentro
# dos 7 dias: protege o computador esquecido aberto. Ajustável por
# AURIMETRICS_SESSAO_INATIVIDADE_MINUTOS (0 desliga, uso local).
SESSAO_INATIVIDADE_MINUTOS_PADRAO = 60
# Desafio da verificação em duas etapas no login: curto e com
# poucas tentativas, para o código de 6 dígitos não virar alvo.
DESAFIO_LOGIN_MINUTOS = 5
MAX_TENTATIVAS_DESAFIO = 5
# Bloqueio simples contra tentativa repetida de senha.
MAX_TENTATIVAS_LOGIN = 8
JANELA_TENTATIVAS_MINUTOS = 15

# Papéis dentro da empresa, do mais amplo para o mais restrito:
# dono gerencia tudo (equipe, agendamento, exclusões); membro gera
# dashboards e exporta; leitor só consulta histórico/alertas e exporta.
PAPEIS = ("dono", "membro", "leitor")
CONVITE_DIAS = 7
RECUPERACAO_HORAS = 1
MAX_RECUPERACOES_POR_HORA = 3


def caminho_banco():
    return os.environ.get("AURIMETRICS_BANCO", CAMINHO_PADRAO)


def _agora():
    return datetime.now(timezone.utc)


def _iso(momento):
    return momento.isoformat()


def conectar():
    caminho = caminho_banco()
    if caminho != ":memory:":
        os.makedirs(os.path.dirname(os.path.abspath(caminho)), exist_ok=True)
    conexao = sqlite3.connect(caminho)
    conexao.row_factory = sqlite3.Row
    conexao.execute("PRAGMA foreign_keys = ON")
    conexao.execute("PRAGMA journal_mode = WAL")
    return conexao


def inicializar():
    """Cria as tabelas se ainda não existirem. Pode rodar toda subida."""
    with conectar() as conexao:
        conexao.executescript(
            """
            CREATE TABLE IF NOT EXISTS empresas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL,
                plano TEXT NOT NULL DEFAULT 'completo',
                criada_em TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS usuarios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empresa_id INTEGER NOT NULL REFERENCES empresas(id),
                nome TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                senha_hash TEXT NOT NULL,
                papel TEXT NOT NULL DEFAULT 'dono',
                ativo INTEGER NOT NULL DEFAULT 1,
                criado_em TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS convites (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empresa_id INTEGER NOT NULL REFERENCES empresas(id),
                email TEXT NOT NULL,
                papel TEXT NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                convidado_por INTEGER REFERENCES usuarios(id),
                criado_em TEXT NOT NULL,
                expira_em TEXT NOT NULL,
                usado_em TEXT
            );
            CREATE TABLE IF NOT EXISTS recuperacoes_senha (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
                token_hash TEXT NOT NULL UNIQUE,
                criado_em TEXT NOT NULL,
                expira_em TEXT NOT NULL,
                usado_em TEXT
            );
            CREATE TABLE IF NOT EXISTS agendamentos (
                empresa_id INTEGER PRIMARY KEY REFERENCES empresas(id),
                ativo INTEGER NOT NULL DEFAULT 0,
                dia_semana INTEGER NOT NULL DEFAULT 0,
                hora TEXT NOT NULL DEFAULT '08:00',
                email_destino TEXT NOT NULL DEFAULT '',
                ultimo_envio_em TEXT,
                atualizado_em TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS metas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empresa_id INTEGER NOT NULL REFERENCES empresas(id),
                modelo TEXT NOT NULL,
                indicador TEXT NOT NULL,
                valor_meta REAL NOT NULL,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL,
                UNIQUE (empresa_id, modelo, indicador)
            );
            CREATE TABLE IF NOT EXISTS auditoria (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empresa_id INTEGER NOT NULL REFERENCES empresas(id),
                usuario_id INTEGER,
                usuario_nome TEXT NOT NULL DEFAULT '',
                acao TEXT NOT NULL,
                detalhe TEXT NOT NULL DEFAULT '',
                criado_em TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_auditoria_empresa
                ON auditoria (empresa_id, criado_em DESC);
            -- Acessos que deram certo (quem e quando), para o dono
            -- conferir. Sem IP, aparelho ou localização: só o
            -- necessário para reconhecer um acesso estranho.
            CREATE TABLE IF NOT EXISTS acessos_conta (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empresa_id INTEGER NOT NULL REFERENCES empresas(id),
                usuario_id INTEGER REFERENCES usuarios(id),
                usuario_nome TEXT NOT NULL DEFAULT '',
                evento TEXT NOT NULL,
                criado_em TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_acessos_empresa
                ON acessos_conta (empresa_id, criado_em DESC);
            CREATE TABLE IF NOT EXISTS sessoes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
                token_hash TEXT NOT NULL UNIQUE,
                csrf TEXT NOT NULL,
                criada_em TEXT NOT NULL,
                expira_em TEXT NOT NULL,
                ultima_atividade_em TEXT
            );
            -- Verificação em duas etapas do dono: segredo do
            -- autenticador (cifrado quando há chave no ambiente,
            -- ver seguranca.py) e códigos de recuperação só como
            -- resumo (hash), de uso único.
            CREATE TABLE IF NOT EXISTS dois_fatores (
                usuario_id INTEGER PRIMARY KEY REFERENCES usuarios(id),
                segredo_guardado TEXT NOT NULL,
                ativo INTEGER NOT NULL DEFAULT 0,
                ultimo_contador INTEGER,
                criado_em TEXT NOT NULL,
                confirmado_em TEXT
            );
            CREATE TABLE IF NOT EXISTS codigos_recuperacao (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
                codigo_hash TEXT NOT NULL UNIQUE,
                criado_em TEXT NOT NULL,
                usado_em TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_codigos_recuperacao_usuario
                ON codigos_recuperacao (usuario_id, usado_em);
            -- Senha conferida, aguardando o código da segunda
            -- etapa: token curto, guardado só como resumo.
            CREATE TABLE IF NOT EXISTS desafios_login (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
                token_hash TEXT NOT NULL UNIQUE,
                tentativas INTEGER NOT NULL DEFAULT 0,
                criado_em TEXT NOT NULL,
                expira_em TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS tentativas_login (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL,
                tentado_em TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS relatorios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empresa_id INTEGER NOT NULL REFERENCES empresas(id),
                usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
                modelo TEXT NOT NULL,
                modelo_nome TEXT NOT NULL,
                nome_arquivo TEXT NOT NULL,
                linhas_processadas INTEGER NOT NULL,
                resultado_json TEXT NOT NULL,
                criado_em TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_relatorios_empresa
                ON relatorios (empresa_id, criado_em DESC);
            CREATE INDEX IF NOT EXISTS idx_sessoes_token
                ON sessoes (token_hash);
            CREATE INDEX IF NOT EXISTS idx_usuarios_empresa
                ON usuarios (empresa_id, ativo);
            CREATE INDEX IF NOT EXISTS idx_convites_empresa
                ON convites (empresa_id, usado_em);
            -- Contabilidade terceirizada: o escritório (empresa da
            -- sessão) atende várias empresas clientes.
            CREATE TABLE IF NOT EXISTS clientes_contabeis (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empresa_id INTEGER NOT NULL REFERENCES empresas(id),
                nome TEXT NOT NULL,
                documento TEXT NOT NULL DEFAULT '',
                contato_email TEXT NOT NULL DEFAULT '',
                regime TEXT NOT NULL DEFAULT '',
                honorario_mensal REAL NOT NULL DEFAULT 0,
                dia_vencimento_honorario INTEGER NOT NULL DEFAULT 10,
                documentos_esperados TEXT NOT NULL DEFAULT '',
                ativo INTEGER NOT NULL DEFAULT 1,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_clientes_contabeis_empresa
                ON clientes_contabeis (empresa_id, ativo);
            CREATE TABLE IF NOT EXISTS documentos_clientes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empresa_id INTEGER NOT NULL REFERENCES empresas(id),
                cliente_id INTEGER NOT NULL
                    REFERENCES clientes_contabeis(id),
                competencia TEXT NOT NULL,
                tipo_documento TEXT NOT NULL,
                observacao TEXT NOT NULL DEFAULT '',
                recebido_em TEXT NOT NULL,
                registrado_por INTEGER REFERENCES usuarios(id),
                criado_em TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_documentos_cliente
                ON documentos_clientes (empresa_id, cliente_id, competencia);
            CREATE TABLE IF NOT EXISTS obrigacoes_contabeis (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empresa_id INTEGER NOT NULL REFERENCES empresas(id),
                cliente_id INTEGER NOT NULL
                    REFERENCES clientes_contabeis(id),
                titulo TEXT NOT NULL,
                tipo TEXT NOT NULL DEFAULT 'outra',
                competencia TEXT NOT NULL,
                vencimento TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pendente',
                responsavel_id INTEGER REFERENCES usuarios(id),
                concluida_em TEXT,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_obrigacoes_empresa
                ON obrigacoes_contabeis (empresa_id, status, vencimento);
            CREATE TABLE IF NOT EXISTS fechamento_itens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empresa_id INTEGER NOT NULL REFERENCES empresas(id),
                cliente_id INTEGER NOT NULL
                    REFERENCES clientes_contabeis(id),
                competencia TEXT NOT NULL,
                item TEXT NOT NULL,
                concluido INTEGER NOT NULL DEFAULT 0,
                concluido_por INTEGER REFERENCES usuarios(id),
                concluido_em TEXT,
                UNIQUE (cliente_id, competencia, item)
            );
            CREATE TABLE IF NOT EXISTS honorarios_contabeis (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empresa_id INTEGER NOT NULL REFERENCES empresas(id),
                cliente_id INTEGER NOT NULL
                    REFERENCES clientes_contabeis(id),
                competencia TEXT NOT NULL,
                valor REAL NOT NULL,
                vencimento TEXT NOT NULL,
                pago_em TEXT,
                forma_pagamento TEXT NOT NULL DEFAULT '',
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL,
                UNIQUE (cliente_id, competencia)
            );
            CREATE INDEX IF NOT EXISTS idx_honorarios_empresa
                ON honorarios_contabeis (empresa_id, competencia);
            CREATE TABLE IF NOT EXISTS tarefas_contabeis (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empresa_id INTEGER NOT NULL REFERENCES empresas(id),
                cliente_id INTEGER NOT NULL
                    REFERENCES clientes_contabeis(id),
                titulo TEXT NOT NULL,
                responsavel_id INTEGER REFERENCES usuarios(id),
                prazo TEXT NOT NULL,
                prioridade TEXT NOT NULL DEFAULT 'normal',
                status TEXT NOT NULL DEFAULT 'aberta',
                criada_por INTEGER REFERENCES usuarios(id),
                concluida_em TEXT,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_tarefas_empresa
                ON tarefas_contabeis (empresa_id, status, prazo);
            -- Assinatura mensal da empresa: teste grátis, ativa ou
            -- pausada. Pausada não apaga nada — o acesso fica só de
            -- leitura até regularizar (ver assinaturas.py).
            CREATE TABLE IF NOT EXISTS assinaturas (
                empresa_id INTEGER PRIMARY KEY REFERENCES empresas(id),
                plano TEXT NOT NULL DEFAULT 'completo',
                status TEXT NOT NULL DEFAULT 'teste',
                origem TEXT NOT NULL DEFAULT 'cadastro',
                teste_fim_em TEXT,
                periodo_fim_em TEXT,
                provedor TEXT NOT NULL DEFAULT '',
                provedor_assinatura_id TEXT NOT NULL DEFAULT '',
                desktop INTEGER NOT NULL DEFAULT 0,
                criado_em TEXT NOT NULL,
                atualizado_em TEXT NOT NULL
            );
            -- Eventos do provedor de pagamento já processados: o
            -- mesmo aviso (webhook) nunca é aplicado duas vezes.
            CREATE TABLE IF NOT EXISTS assinatura_eventos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provedor TEXT NOT NULL,
                provedor_evento_id TEXT NOT NULL,
                empresa_id INTEGER REFERENCES empresas(id),
                tipo TEXT NOT NULL,
                processado_em TEXT NOT NULL,
                UNIQUE (provedor, provedor_evento_id)
            );
            """
        )
        # Bancos criados antes dos papéis: acrescenta as colunas que
        # faltam. Quem já existia era o único usuário da empresa,
        # portanto entra como dono e ativo.
        colunas = {linha[1] for linha in
                   conexao.execute("PRAGMA table_info(usuarios)")}
        if "papel" not in colunas:
            conexao.execute(
                "ALTER TABLE usuarios ADD COLUMN papel TEXT NOT NULL"
                " DEFAULT 'dono'")
        colunas_rel = {linha[1] for linha in
                       conexao.execute("PRAGMA table_info(relatorios)")}
        if "unidade" not in colunas_rel:
            conexao.execute(
                "ALTER TABLE relatorios ADD COLUMN unidade TEXT NOT NULL"
                " DEFAULT ''")
        if "ativo" not in colunas:
            conexao.execute(
                "ALTER TABLE usuarios ADD COLUMN ativo INTEGER NOT NULL"
                " DEFAULT 1")
        # Bancos criados antes dos planos: empresa existente entra no
        # Completo, que é o que ela já usava (tudo liberado).
        # Bancos criados antes da expiração por inatividade: a
        # última atividade começa valendo a criação da sessão.
        colunas_sessoes = {linha[1] for linha in
                           conexao.execute("PRAGMA table_info(sessoes)")}
        if "ultima_atividade_em" not in colunas_sessoes:
            conexao.execute(
                "ALTER TABLE sessoes ADD COLUMN ultima_atividade_em TEXT")
            conexao.execute(
                "UPDATE sessoes SET ultima_atividade_em = criada_em"
                " WHERE ultima_atividade_em IS NULL")
        colunas_empresas = {linha[1] for linha in
                            conexao.execute("PRAGMA table_info(empresas)")}
        if "plano" not in colunas_empresas:
            conexao.execute(
                "ALTER TABLE empresas ADD COLUMN plano TEXT NOT NULL"
                " DEFAULT 'completo'")
        # Empresas criadas antes das assinaturas: entram como ativas
        # sem vencimento (já usavam o sistema antes da cobrança
        # existir). Contas novas nascem em teste grátis.
        colunas_assinatura = {linha[1] for linha in
                              conexao.execute(
                                  "PRAGMA table_info(assinaturas)")}
        if "desktop" not in colunas_assinatura:
            conexao.execute(
                "ALTER TABLE assinaturas ADD COLUMN desktop"
                " INTEGER NOT NULL DEFAULT 0")
        conexao.execute(
            "INSERT OR IGNORE INTO assinaturas"
            " (empresa_id, plano, status, origem, criado_em,"
            "  atualizado_em)"
            " SELECT id, plano, 'ativa', 'anterior_assinatura',"
            "        criada_em, criada_em FROM empresas")


# ---------- Empresas e usuários ----------

def criar_empresa_e_usuario(nome_empresa, nome_usuario, email, senha_hash,
                            plano="completo", dias_gratis=7,
                            origem="cadastro"):
    """Cria a empresa e o primeiro usuário dela, numa transação só.

    A empresa nasce em teste grátis (dias_gratis); cliente de site da
    Skyauri entra com o primeiro mês grátis (origem própria).
    """
    momento = _agora()
    agora = _iso(momento)
    with conectar() as conexao:
        cursor = conexao.execute(
            "INSERT INTO empresas (nome, plano, criada_em) VALUES (?, ?, ?)",
            (nome_empresa, plano, agora),
        )
        empresa_id = cursor.lastrowid
        conexao.execute(
            "INSERT INTO assinaturas (empresa_id, plano, status, origem,"
            " teste_fim_em, criado_em, atualizado_em)"
            " VALUES (?, ?, 'teste', ?, ?, ?, ?)",
            (empresa_id, plano, origem,
             _iso(momento + timedelta(days=dias_gratis)), agora, agora),
        )
        cursor = conexao.execute(
            "INSERT INTO usuarios (empresa_id, nome, email, senha_hash,"
            " papel, ativo, criado_em) VALUES (?, ?, ?, ?, 'dono', 1, ?)",
            (empresa_id, nome_usuario, email, senha_hash, agora),
        )
        usuario_id = cursor.lastrowid
    return empresa_id, usuario_id


def obter_plano_empresa(empresa_id):
    with conectar() as conexao:
        linha = conexao.execute(
            "SELECT plano FROM empresas WHERE id = ?",
            (empresa_id,)).fetchone()
    return linha["plano"] if linha else None


def definir_plano_empresa(empresa_id, plano):
    """Troca o plano da empresa. Não apaga dado nenhum: módulos fora
    do novo plano só ficam escondidos até um plano que os inclua."""
    with conectar() as conexao:
        cursor = conexao.execute(
            "UPDATE empresas SET plano = ? WHERE id = ?",
            (plano, empresa_id))
        conexao.execute(
            "UPDATE assinaturas SET plano = ?, atualizado_em = ?"
            " WHERE empresa_id = ?",
            (plano, _iso(_agora()), empresa_id))
        return cursor.rowcount > 0


# ---------- Assinatura mensal ----------

def obter_assinatura(empresa_id):
    with conectar() as conexao:
        linha = conexao.execute(
            "SELECT empresa_id, plano, status, origem, teste_fim_em,"
            "       periodo_fim_em, provedor, provedor_assinatura_id,"
            "       desktop, criado_em, atualizado_em"
            " FROM assinaturas WHERE empresa_id = ?",
            (empresa_id,)).fetchone()
    return dict(linha) if linha else None


def atualizar_assinatura(empresa_id, **campos):
    """Atualiza só os campos conhecidos da assinatura da empresa."""
    permitidos = {"plano", "status", "origem", "teste_fim_em",
                  "periodo_fim_em", "provedor",
                  "provedor_assinatura_id", "desktop"}
    mudancas = {c: v for c, v in campos.items() if c in permitidos}
    if not mudancas:
        return False
    atribuicoes = ", ".join(f"{campo} = ?" for campo in mudancas)
    with conectar() as conexao:
        cursor = conexao.execute(
            f"UPDATE assinaturas SET {atribuicoes}, atualizado_em = ?"
            " WHERE empresa_id = ?",
            (*mudancas.values(), _iso(_agora()), empresa_id))
        return cursor.rowcount > 0


def registrar_evento_assinatura(provedor, evento_id, empresa_id, tipo):
    """True se o evento é novo; False se já tinha sido processado
    (aviso repetido do provedor não aplica o efeito duas vezes)."""
    with conectar() as conexao:
        cursor = conexao.execute(
            "INSERT OR IGNORE INTO assinatura_eventos"
            " (provedor, provedor_evento_id, empresa_id, tipo,"
            "  processado_em) VALUES (?, ?, ?, ?, ?)",
            (provedor, evento_id, empresa_id, tipo, _iso(_agora())))
        return cursor.rowcount > 0


def buscar_empresa_por_assinatura_provedor(provedor, assinatura_id):
    if not assinatura_id:
        return None
    with conectar() as conexao:
        linha = conexao.execute(
            "SELECT empresa_id FROM assinaturas"
            " WHERE provedor = ? AND provedor_assinatura_id = ?",
            (provedor, assinatura_id)).fetchone()
    return linha["empresa_id"] if linha else None


def buscar_usuario_por_email(email, somente_ativos=True):
    filtro_ativo = " AND u.ativo = 1" if somente_ativos else ""
    with conectar() as conexao:
        linha = conexao.execute(
            "SELECT u.id, u.empresa_id, u.nome, u.email, u.senha_hash,"
            "       u.papel, u.ativo, e.nome AS empresa_nome,"
            "       e.plano AS empresa_plano"
            " FROM usuarios u JOIN empresas e ON e.id = u.empresa_id"
            f" WHERE u.email = ?{filtro_ativo}",
            (email,),
        ).fetchone()
    return dict(linha) if linha else None


# ---------- Sessões ----------

def _hash_token(token):
    # O banco guarda só o resumo do token: se o arquivo vazar, os
    # tokens das sessões abertas não podem ser reutilizados.
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def minutos_inatividade_sessao():
    """Minutos sem uso até a sessão pedir login de novo (0 desliga)."""
    bruto = os.environ.get("AURIMETRICS_SESSAO_INATIVIDADE_MINUTOS", "")
    try:
        return max(0, int(bruto))
    except ValueError:
        return SESSAO_INATIVIDADE_MINUTOS_PADRAO


def criar_sessao(usuario_id):
    """Cria a sessão e devolve (token, csrf) para o cookie e a tela."""
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    agora = _agora()
    with conectar() as conexao:
        conexao.execute(
            "INSERT INTO sessoes (usuario_id, token_hash, csrf, criada_em,"
            " expira_em, ultima_atividade_em) VALUES (?, ?, ?, ?, ?, ?)",
            (usuario_id, _hash_token(token), csrf,
             _iso(agora), _iso(agora + timedelta(days=SESSAO_DIAS)),
             _iso(agora)),
        )
    return token, csrf


def buscar_sessao(token):
    """Usuário e empresa da sessão, ou None se inválida/expirada.

    Expira de dois jeitos: no prazo máximo (SESSAO_DIAS) e por
    inatividade (minutos sem nenhum pedido). Cada pedido válido
    renova a última atividade, com no máximo uma gravação por
    minuto para não escrever no banco a cada clique.
    """
    if not token:
        return None
    agora = _agora()
    with conectar() as conexao:
        linha = conexao.execute(
            "SELECT s.csrf, s.expira_em, s.ultima_atividade_em,"
            "       s.criada_em, u.id AS usuario_id,"
            "       u.nome AS usuario_nome,"
            "       u.email, u.papel, u.empresa_id,"
            "       e.nome AS empresa_nome, e.plano AS empresa_plano"
            " FROM sessoes s"
            " JOIN usuarios u ON u.id = s.usuario_id"
            " JOIN empresas e ON e.id = u.empresa_id"
            " WHERE s.token_hash = ? AND u.ativo = 1",
            (_hash_token(token),),
        ).fetchone()
        if linha is None:
            return None
        ultima = linha["ultima_atividade_em"] or linha["criada_em"]
        limite_inatividade = minutos_inatividade_sessao()
        parada_desde = _iso(agora - timedelta(
            minutes=limite_inatividade)) if limite_inatividade else None
        if linha["expira_em"] <= _iso(agora) or (
                parada_desde is not None and ultima <= parada_desde):
            conexao.execute("DELETE FROM sessoes WHERE token_hash = ?",
                            (_hash_token(token),))
            return None
        if ultima <= _iso(agora - timedelta(seconds=60)):
            conexao.execute(
                "UPDATE sessoes SET ultima_atividade_em = ?"
                " WHERE token_hash = ?",
                (_iso(agora), _hash_token(token)))
    sessao = dict(linha)
    sessao.pop("ultima_atividade_em", None)
    sessao.pop("criada_em", None)
    return sessao


def encerrar_sessao(token):
    if not token:
        return
    with conectar() as conexao:
        conexao.execute("DELETE FROM sessoes WHERE token_hash = ?",
                        (_hash_token(token),))


def encerrar_outras_sessoes(usuario_id, token_atual):
    """Encerra as sessões do usuário, menos a atual.

    Usado ao ativar/desativar a verificação em duas etapas: quem
    estava logado em outro aparelho entra de novo, já com a
    proteção nova valendo.
    """
    with conectar() as conexao:
        conexao.execute(
            "DELETE FROM sessoes WHERE usuario_id = ?"
            " AND token_hash <> ?",
            (usuario_id, _hash_token(token_atual or "")))


def encerrar_todas_sessoes(usuario_id):
    """Desconecta o usuário de todos os aparelhos, inclusive este.

    Devolve quantas sessões foram encerradas.
    """
    with conectar() as conexao:
        cursor = conexao.execute(
            "DELETE FROM sessoes WHERE usuario_id = ?", (usuario_id,))
        return cursor.rowcount


# ---------- Registro de acessos ----------

# Acesso antigo não precisa ficar para sempre: guarda 180 dias.
ACESSOS_RETENCAO_DIAS = 180


def registrar_acesso(empresa_id, usuario_id, usuario_nome, evento):
    """Registra um acesso que deu certo (quem e quando).

    Não guarda IP, aparelho nem localização. Registros com mais de
    ACESSOS_RETENCAO_DIAS são apagados na mesma gravação.
    """
    agora = _agora()
    with conectar() as conexao:
        conexao.execute(
            "INSERT INTO acessos_conta (empresa_id, usuario_id,"
            " usuario_nome, evento, criado_em) VALUES (?, ?, ?, ?, ?)",
            (empresa_id, usuario_id, (usuario_nome or "")[:120],
             evento, _iso(agora)))
        conexao.execute(
            "DELETE FROM acessos_conta WHERE criado_em <= ?",
            (_iso(agora - timedelta(days=ACESSOS_RETENCAO_DIAS)),))


def listar_acessos(empresa_id, limite=100):
    """Acessos recentes da empresa, do mais novo para o mais antigo."""
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT id, usuario_nome, evento, criado_em"
            " FROM acessos_conta WHERE empresa_id = ?"
            " ORDER BY criado_em DESC, id DESC LIMIT ?",
            (empresa_id, limite)).fetchall()
    return [dict(linha) for linha in linhas]


# ---------- Verificação em duas etapas ----------

def estado_dois_fatores(usuario_id):
    with conectar() as conexao:
        linha = conexao.execute(
            "SELECT ativo, confirmado_em FROM dois_fatores"
            " WHERE usuario_id = ?", (usuario_id,)).fetchone()
        restantes = conexao.execute(
            "SELECT COUNT(*) FROM codigos_recuperacao"
            " WHERE usuario_id = ? AND usado_em IS NULL",
            (usuario_id,)).fetchone()[0]
    return {
        "ativo": bool(linha and linha["ativo"]),
        "pendente": bool(linha and not linha["ativo"]),
        "confirmado_em": linha["confirmado_em"] if linha else None,
        "codigos_recuperacao_restantes": restantes if linha else 0,
    }


def dois_fatores_ativo(usuario_id):
    return estado_dois_fatores(usuario_id)["ativo"]


def iniciar_dois_fatores(usuario_id, segredo_guardado):
    """Guarda o segredo pendente. False se já estiver ativo."""
    agora = _iso(_agora())
    with conectar() as conexao:
        atual = conexao.execute(
            "SELECT ativo FROM dois_fatores WHERE usuario_id = ?",
            (usuario_id,)).fetchone()
        if atual is not None and atual["ativo"]:
            return False
        conexao.execute(
            "INSERT INTO dois_fatores (usuario_id, segredo_guardado,"
            " ativo, ultimo_contador, criado_em, confirmado_em)"
            " VALUES (?, ?, 0, NULL, ?, NULL)"
            " ON CONFLICT(usuario_id) DO UPDATE SET"
            " segredo_guardado = excluded.segredo_guardado, ativo = 0,"
            " ultimo_contador = NULL, criado_em = excluded.criado_em,"
            " confirmado_em = NULL",
            (usuario_id, segredo_guardado, agora))
        conexao.execute(
            "DELETE FROM codigos_recuperacao WHERE usuario_id = ?",
            (usuario_id,))
    return True


def dados_dois_fatores(usuario_id, somente_ativo=False):
    """Segredo guardado e último contador usado, ou None."""
    filtro = " AND ativo = 1" if somente_ativo else ""
    with conectar() as conexao:
        linha = conexao.execute(
            "SELECT segredo_guardado, ativo, ultimo_contador"
            f" FROM dois_fatores WHERE usuario_id = ?{filtro}",
            (usuario_id,)).fetchone()
    return dict(linha) if linha else None


def confirmar_dois_fatores(usuario_id, contador, hashes_codigos):
    """Ativa a verificação e guarda os códigos de recuperação (hash)."""
    agora = _iso(_agora())
    with conectar() as conexao:
        cursor = conexao.execute(
            "UPDATE dois_fatores SET ativo = 1, confirmado_em = ?,"
            " ultimo_contador = ? WHERE usuario_id = ? AND ativo = 0",
            (agora, contador, usuario_id))
        if not cursor.rowcount:
            return False
        conexao.execute(
            "DELETE FROM codigos_recuperacao WHERE usuario_id = ?",
            (usuario_id,))
        conexao.executemany(
            "INSERT INTO codigos_recuperacao"
            " (usuario_id, codigo_hash, criado_em) VALUES (?, ?, ?)",
            [(usuario_id, codigo_hash, agora)
             for codigo_hash in hashes_codigos])
    return True


def registrar_contador_totp(usuario_id, contador):
    """Marca o passo do código como usado; False se já foi usado.

    É a trava contra reutilizar o mesmo código de 6 dígitos dentro
    da janela de validade dele.
    """
    with conectar() as conexao:
        cursor = conexao.execute(
            "UPDATE dois_fatores SET ultimo_contador = ?"
            " WHERE usuario_id = ? AND ativo = 1"
            " AND (ultimo_contador IS NULL OR ultimo_contador < ?)",
            (contador, usuario_id, contador))
        return cursor.rowcount > 0


def usar_codigo_recuperacao(usuario_id, codigo_hash):
    """Consome um código de recuperação; devolve quantos restam.

    None se o código não existe ou já foi usado. A marcação é numa
    atualização só, então o mesmo código não vale duas vezes nem
    em pedidos simultâneos.
    """
    with conectar() as conexao:
        cursor = conexao.execute(
            "UPDATE codigos_recuperacao SET usado_em = ?"
            " WHERE usuario_id = ? AND codigo_hash = ?"
            " AND usado_em IS NULL",
            (_iso(_agora()), usuario_id, codigo_hash))
        if not cursor.rowcount:
            return None
        return conexao.execute(
            "SELECT COUNT(*) FROM codigos_recuperacao"
            " WHERE usuario_id = ? AND usado_em IS NULL",
            (usuario_id,)).fetchone()[0]


def substituir_codigos_recuperacao(usuario_id, hashes_codigos):
    """Troca todos os códigos de recuperação (os antigos morrem)."""
    agora = _iso(_agora())
    with conectar() as conexao:
        conexao.execute(
            "DELETE FROM codigos_recuperacao WHERE usuario_id = ?",
            (usuario_id,))
        conexao.executemany(
            "INSERT INTO codigos_recuperacao"
            " (usuario_id, codigo_hash, criado_em) VALUES (?, ?, ?)",
            [(usuario_id, codigo_hash, agora)
             for codigo_hash in hashes_codigos])


def desativar_dois_fatores(usuario_id):
    with conectar() as conexao:
        conexao.execute(
            "DELETE FROM codigos_recuperacao WHERE usuario_id = ?",
            (usuario_id,))
        cursor = conexao.execute(
            "DELETE FROM dois_fatores WHERE usuario_id = ?",
            (usuario_id,))
        return cursor.rowcount > 0


# ---------- Desafio de login (segunda etapa) ----------

def criar_desafio_login(usuario_id):
    """Token curto pós-senha, aguardando o código. Um por usuário."""
    token = secrets.token_urlsafe(32)
    agora = _agora()
    with conectar() as conexao:
        conexao.execute("DELETE FROM desafios_login WHERE usuario_id = ?",
                        (usuario_id,))
        conexao.execute(
            "INSERT INTO desafios_login (usuario_id, token_hash,"
            " tentativas, criado_em, expira_em) VALUES (?, ?, 0, ?, ?)",
            (usuario_id, _hash_token(token), _iso(agora),
             _iso(agora + timedelta(minutes=DESAFIO_LOGIN_MINUTOS))))
    return token


def buscar_desafio_login(token):
    """Usuário do desafio, ou None se inválido/expirado/esgotado."""
    if not token or not isinstance(token, str):
        return None
    with conectar() as conexao:
        linha = conexao.execute(
            "SELECT d.tentativas, d.expira_em, u.id, u.empresa_id,"
            "       u.nome, u.email, u.papel,"
            "       e.nome AS empresa_nome, e.plano AS empresa_plano"
            " FROM desafios_login d"
            " JOIN usuarios u ON u.id = d.usuario_id"
            " JOIN empresas e ON e.id = u.empresa_id"
            " WHERE d.token_hash = ? AND u.ativo = 1",
            (_hash_token(token),)).fetchone()
        if linha is None:
            return None
        if (linha["expira_em"] <= _iso(_agora())
                or linha["tentativas"] >= MAX_TENTATIVAS_DESAFIO):
            conexao.execute(
                "DELETE FROM desafios_login WHERE token_hash = ?",
                (_hash_token(token),))
            return None
    return dict(linha)


def registrar_falha_desafio(token):
    """Conta a tentativa errada; esgotou, o desafio morre."""
    with conectar() as conexao:
        conexao.execute(
            "UPDATE desafios_login SET tentativas = tentativas + 1"
            " WHERE token_hash = ?", (_hash_token(token),))
        linha = conexao.execute(
            "SELECT tentativas FROM desafios_login WHERE token_hash = ?",
            (_hash_token(token),)).fetchone()
        if linha is None:
            return MAX_TENTATIVAS_DESAFIO
        if linha["tentativas"] >= MAX_TENTATIVAS_DESAFIO:
            conexao.execute(
                "DELETE FROM desafios_login WHERE token_hash = ?",
                (_hash_token(token),))
        return linha["tentativas"]


def concluir_desafio_login(token):
    with conectar() as conexao:
        conexao.execute("DELETE FROM desafios_login WHERE token_hash = ?",
                        (_hash_token(token),))


# ---------- Tentativas de login ----------

def registrar_tentativa_login(email):
    with conectar() as conexao:
        conexao.execute(
            "INSERT INTO tentativas_login (email, tentado_em) VALUES (?, ?)",
            (email, _iso(_agora())),
        )


def login_bloqueado(email):
    limite = _iso(_agora() - timedelta(minutes=JANELA_TENTATIVAS_MINUTOS))
    with conectar() as conexao:
        total = conexao.execute(
            "SELECT COUNT(*) FROM tentativas_login"
            " WHERE email = ? AND tentado_em > ?",
            (email, limite),
        ).fetchone()[0]
    return total >= MAX_TENTATIVAS_LOGIN


def limpar_tentativas_login(email):
    with conectar() as conexao:
        conexao.execute("DELETE FROM tentativas_login WHERE email = ?", (email,))


# ---------- Histórico de relatórios ----------

def salvar_relatorio(empresa_id, usuario_id, nome_arquivo, resultado,
                     unidade=""):
    with conectar() as conexao:
        cursor = conexao.execute(
            "INSERT INTO relatorios (empresa_id, usuario_id, modelo, modelo_nome,"
            " nome_arquivo, linhas_processadas, resultado_json, unidade,"
            " criado_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (empresa_id, usuario_id, resultado["modelo"],
             resultado["modelo_nome"], nome_arquivo,
             resultado["linhas_processadas"],
             json.dumps(resultado, ensure_ascii=False),
             (unidade or "")[:80], _iso(_agora())),
        )
        return cursor.lastrowid


def listar_relatorios(empresa_id, limite=50):
    """Resumo do histórico da empresa, do mais recente para o mais antigo."""
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT r.id, r.modelo, r.modelo_nome, r.nome_arquivo, r.unidade,"
            "       r.linhas_processadas, r.criado_em, u.nome AS usuario_nome"
            " FROM relatorios r JOIN usuarios u ON u.id = r.usuario_id"
            " WHERE r.empresa_id = ?"
            " ORDER BY r.criado_em DESC, r.id DESC LIMIT ?",
            (empresa_id, limite),
        ).fetchall()
    return [dict(linha) for linha in linhas]


def buscar_relatorio(empresa_id, relatorio_id):
    """Relatório completo, somente se pertencer à empresa da sessão."""
    with conectar() as conexao:
        linha = conexao.execute(
            "SELECT id, modelo, nome_arquivo, criado_em, resultado_json"
            " FROM relatorios WHERE id = ? AND empresa_id = ?",
            (relatorio_id, empresa_id),
        ).fetchone()
    if linha is None:
        return None
    registro = dict(linha)
    registro["resultado"] = json.loads(registro.pop("resultado_json"))
    return registro


def excluir_relatorio(empresa_id, relatorio_id):
    with conectar() as conexao:
        cursor = conexao.execute(
            "DELETE FROM relatorios WHERE id = ? AND empresa_id = ?",
            (relatorio_id, empresa_id),
        )
        return cursor.rowcount > 0


def ultimos_relatorios_por_modelo(empresa_id):
    """Resultado mais recente de cada modelo, para o painel de alertas."""
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT id, modelo, modelo_nome, criado_em, resultado_json"
            " FROM relatorios WHERE empresa_id = ?"
            " ORDER BY criado_em DESC, id DESC",
            (empresa_id,),
        ).fetchall()
    ultimos = {}
    for linha in linhas:
        if linha["modelo"] not in ultimos:
            registro = dict(linha)
            registro["resultado"] = json.loads(registro.pop("resultado_json"))
            ultimos[linha["modelo"]] = registro
    return list(ultimos.values())


# ---------- Equipe: papéis e convites ----------

def listar_membros(empresa_id):
    """Usuários ativos da empresa, donos primeiro."""
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT id, nome, email, papel, criado_em FROM usuarios"
            " WHERE empresa_id = ? AND ativo = 1"
            " ORDER BY CASE papel WHEN 'dono' THEN 0 WHEN 'membro' THEN 1"
            " ELSE 2 END, nome",
            (empresa_id,),
        ).fetchall()
    return [dict(linha) for linha in linhas]


def buscar_membro(empresa_id, usuario_id):
    with conectar() as conexao:
        linha = conexao.execute(
            "SELECT id, nome, email, papel FROM usuarios"
            " WHERE id = ? AND empresa_id = ? AND ativo = 1",
            (usuario_id, empresa_id),
        ).fetchone()
    return dict(linha) if linha else None


def contar_donos(empresa_id):
    with conectar() as conexao:
        return conexao.execute(
            "SELECT COUNT(*) FROM usuarios"
            " WHERE empresa_id = ? AND papel = 'dono' AND ativo = 1",
            (empresa_id,),
        ).fetchone()[0]


def alterar_papel(empresa_id, usuario_id, papel):
    with conectar() as conexao:
        cursor = conexao.execute(
            "UPDATE usuarios SET papel = ?"
            " WHERE id = ? AND empresa_id = ? AND ativo = 1",
            (papel, usuario_id, empresa_id),
        )
        return cursor.rowcount > 0


def remover_membro(empresa_id, usuario_id):
    """Desativa o usuário e encerra as sessões dele.

    O registro fica (desativado) para o histórico continuar mostrando
    quem gerou cada relatório; o acesso é cortado na hora. Se a pessoa
    for convidada de novo, a conta é reativada ao aceitar o convite.
    """
    with conectar() as conexao:
        cursor = conexao.execute(
            "UPDATE usuarios SET ativo = 0"
            " WHERE id = ? AND empresa_id = ? AND ativo = 1",
            (usuario_id, empresa_id),
        )
        if cursor.rowcount:
            conexao.execute("DELETE FROM sessoes WHERE usuario_id = ?",
                            (usuario_id,))
        return cursor.rowcount > 0


def criar_convite(empresa_id, email, papel, convidado_por):
    """Cria o convite e devolve o token (só o resumo fica no banco).

    Um convite novo para o mesmo e-mail na mesma empresa invalida o
    anterior ainda pendente.
    """
    token = secrets.token_urlsafe(32)
    agora = _agora()
    with conectar() as conexao:
        conexao.execute(
            "UPDATE convites SET usado_em = ?"
            " WHERE empresa_id = ? AND email = ? AND usado_em IS NULL",
            (_iso(agora), empresa_id, email),
        )
        conexao.execute(
            "INSERT INTO convites (empresa_id, email, papel, token_hash,"
            " convidado_por, criado_em, expira_em)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (empresa_id, email, papel, _hash_token(token), convidado_por,
             _iso(agora), _iso(agora + timedelta(days=CONVITE_DIAS))),
        )
    return token


def listar_convites_pendentes(empresa_id):
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT id, email, papel, criado_em, expira_em FROM convites"
            " WHERE empresa_id = ? AND usado_em IS NULL AND expira_em > ?"
            " ORDER BY criado_em DESC",
            (empresa_id, _iso(_agora())),
        ).fetchall()
    return [dict(linha) for linha in linhas]


def cancelar_convite(empresa_id, convite_id):
    with conectar() as conexao:
        cursor = conexao.execute(
            "UPDATE convites SET usado_em = ?"
            " WHERE id = ? AND empresa_id = ? AND usado_em IS NULL",
            (_iso(_agora()), convite_id, empresa_id),
        )
        return cursor.rowcount > 0


def aceitar_convite(token, nome, senha_hash):
    """Aceita o convite criando (ou reativando) o usuário na empresa.

    Devolve (usuario_id, empresa_id, empresa_nome, email, papel,
    empresa_plano) ou
    None se o convite não existe, expirou ou já foi usado. Levanta
    ValueError se o e-mail já pertence a uma conta ativa.
    """
    agora = _agora()
    with conectar() as conexao:
        convite = conexao.execute(
            "SELECT c.id, c.empresa_id, c.email, c.papel, c.expira_em,"
            "       e.nome AS empresa_nome, e.plano AS empresa_plano"
            " FROM convites c JOIN empresas e ON e.id = c.empresa_id"
            " WHERE c.token_hash = ? AND c.usado_em IS NULL",
            (_hash_token(token),),
        ).fetchone()
        if convite is None or convite["expira_em"] <= _iso(agora):
            return None
        existente = conexao.execute(
            "SELECT id, ativo FROM usuarios WHERE email = ?",
            (convite["email"],),
        ).fetchone()
        if existente is not None and existente["ativo"]:
            raise ValueError("email_em_uso")
        if existente is not None:
            # Conta desativada (removida antes): reativa na empresa do
            # convite, com o papel convidado e a senha nova.
            usuario_id = existente["id"]
            conexao.execute(
                "UPDATE usuarios SET empresa_id = ?, nome = ?,"
                " senha_hash = ?, papel = ?, ativo = 1 WHERE id = ?",
                (convite["empresa_id"], nome, senha_hash,
                 convite["papel"], usuario_id),
            )
            conexao.execute("DELETE FROM sessoes WHERE usuario_id = ?",
                            (usuario_id,))
        else:
            cursor = conexao.execute(
                "INSERT INTO usuarios (empresa_id, nome, email,"
                " senha_hash, papel, ativo, criado_em)"
                " VALUES (?, ?, ?, ?, ?, 1, ?)",
                (convite["empresa_id"], nome, convite["email"],
                 senha_hash, convite["papel"], _iso(agora)),
            )
            usuario_id = cursor.lastrowid
        conexao.execute("UPDATE convites SET usado_em = ? WHERE id = ?",
                        (_iso(agora), convite["id"]))
    return (usuario_id, convite["empresa_id"], convite["empresa_nome"],
            convite["email"], convite["papel"], convite["empresa_plano"])


# ---------- Recuperação de senha ----------

def contar_recuperacoes_recentes(usuario_id):
    limite = _iso(_agora() - timedelta(hours=1))
    with conectar() as conexao:
        return conexao.execute(
            "SELECT COUNT(*) FROM recuperacoes_senha"
            " WHERE usuario_id = ? AND criado_em > ?",
            (usuario_id, limite),
        ).fetchone()[0]


def criar_recuperacao(usuario_id):
    """Token de uso único, válido por RECUPERACAO_HORAS.

    Pedir um novo invalida os anteriores ainda não usados.
    """
    token = secrets.token_urlsafe(32)
    agora = _agora()
    with conectar() as conexao:
        conexao.execute(
            "UPDATE recuperacoes_senha SET usado_em = ?"
            " WHERE usuario_id = ? AND usado_em IS NULL",
            (_iso(agora), usuario_id),
        )
        conexao.execute(
            "INSERT INTO recuperacoes_senha (usuario_id, token_hash,"
            " criado_em, expira_em) VALUES (?, ?, ?, ?)",
            (usuario_id, _hash_token(token), _iso(agora),
             _iso(agora + timedelta(hours=RECUPERACAO_HORAS))),
        )
    return token


def concluir_recuperacao(token, senha_hash):
    """Troca a senha se o token for válido; encerra todas as sessões."""
    agora = _agora()
    with conectar() as conexao:
        linha = conexao.execute(
            "SELECT r.id, r.usuario_id, r.expira_em, u.email, u.nome,"
            " u.empresa_id"
            " FROM recuperacoes_senha r"
            " JOIN usuarios u ON u.id = r.usuario_id"
            " WHERE r.token_hash = ? AND r.usado_em IS NULL AND u.ativo = 1",
            (_hash_token(token),),
        ).fetchone()
        if linha is None or linha["expira_em"] <= _iso(agora):
            return False
        conexao.execute("UPDATE usuarios SET senha_hash = ? WHERE id = ?",
                        (senha_hash, linha["usuario_id"]))
        conexao.execute(
            "UPDATE recuperacoes_senha SET usado_em = ? WHERE id = ?",
            (_iso(agora), linha["id"]))
        # Senha trocada: nenhuma sessão antiga continua valendo.
        conexao.execute("DELETE FROM sessoes WHERE usuario_id = ?",
                        (linha["usuario_id"],))
        conexao.execute("DELETE FROM tentativas_login WHERE email = ?",
                        (linha["email"],))
    return {"usuario_id": linha["usuario_id"], "nome": linha["nome"],
            "empresa_id": linha["empresa_id"]}


# ---------- Agendamento de relatório por e-mail ----------

def obter_agendamento(empresa_id):
    with conectar() as conexao:
        linha = conexao.execute(
            "SELECT empresa_id, ativo, dia_semana, hora, email_destino,"
            " ultimo_envio_em FROM agendamentos WHERE empresa_id = ?",
            (empresa_id,),
        ).fetchone()
    if linha is None:
        return {"empresa_id": empresa_id, "ativo": 0, "dia_semana": 0,
                "hora": "08:00", "email_destino": "",
                "ultimo_envio_em": None}
    return dict(linha)


def salvar_agendamento(empresa_id, ativo, dia_semana, hora, email_destino):
    with conectar() as conexao:
        conexao.execute(
            "INSERT INTO agendamentos (empresa_id, ativo, dia_semana,"
            " hora, email_destino, atualizado_em) VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(empresa_id) DO UPDATE SET ativo = excluded.ativo,"
            " dia_semana = excluded.dia_semana, hora = excluded.hora,"
            " email_destino = excluded.email_destino,"
            " atualizado_em = excluded.atualizado_em",
            (empresa_id, 1 if ativo else 0, dia_semana, hora,
             email_destino, _iso(_agora())),
        )
    return obter_agendamento(empresa_id)


def listar_agendamentos_ativos():
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT a.empresa_id, a.dia_semana, a.hora, a.email_destino,"
            " a.ultimo_envio_em, e.nome AS empresa_nome,"
            " e.plano AS empresa_plano"
            " FROM agendamentos a JOIN empresas e ON e.id = a.empresa_id"
            " WHERE a.ativo = 1 AND a.email_destino <> ''",
        ).fetchall()
    return [dict(linha) for linha in linhas]


def registrar_envio_agendamento(empresa_id, quando_iso):
    with conectar() as conexao:
        conexao.execute(
            "UPDATE agendamentos SET ultimo_envio_em = ?"
            " WHERE empresa_id = ?",
            (quando_iso, empresa_id),
        )


# ---------- Metas (meta x realizado) ----------

def definir_meta(empresa_id, modelo, indicador, valor_meta):
    agora = _iso(_agora())
    with conectar() as conexao:
        conexao.execute(
            "INSERT INTO metas (empresa_id, modelo, indicador, valor_meta,"
            " criado_em, atualizado_em) VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(empresa_id, modelo, indicador) DO UPDATE SET"
            " valor_meta = excluded.valor_meta,"
            " atualizado_em = excluded.atualizado_em",
            (empresa_id, modelo, indicador, valor_meta, agora, agora),
        )
    return listar_metas(empresa_id)


def listar_metas(empresa_id):
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT id, modelo, indicador, valor_meta, atualizado_em"
            " FROM metas WHERE empresa_id = ? ORDER BY modelo, indicador",
            (empresa_id,),
        ).fetchall()
    return [dict(linha) for linha in linhas]


def excluir_meta(empresa_id, meta_id):
    with conectar() as conexao:
        cursor = conexao.execute(
            "DELETE FROM metas WHERE id = ? AND empresa_id = ?",
            (meta_id, empresa_id),
        )
        return cursor.rowcount > 0


# ---------- Comparar filiais/unidades ----------

def ultimos_relatorios_por_unidade(empresa_id, modelo):
    """Relatório mais recente de cada unidade, num modelo só."""
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT id, unidade, modelo_nome, criado_em, resultado_json"
            " FROM relatorios WHERE empresa_id = ? AND modelo = ?"
            " AND unidade <> '' ORDER BY criado_em DESC, id DESC",
            (empresa_id, modelo),
        ).fetchall()
    ultimos = {}
    for linha in linhas:
        if linha["unidade"] not in ultimos:
            registro = dict(linha)
            registro["resultado"] = json.loads(registro.pop("resultado_json"))
            ultimos[linha["unidade"]] = registro
    return sorted(ultimos.values(), key=lambda r: r["unidade"].lower())


def unidades_da_empresa(empresa_id):
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT DISTINCT unidade FROM relatorios"
            " WHERE empresa_id = ? AND unidade <> '' ORDER BY unidade",
            (empresa_id,),
        ).fetchall()
    return [linha[0] for linha in linhas]


# ---------- Auditoria de ações ----------

def registrar_auditoria(empresa_id, usuario_id, usuario_nome, acao,
                        detalhe=""):
    """Registra quem fez o quê e quando. Nunca gravar token ou senha."""
    with conectar() as conexao:
        conexao.execute(
            "INSERT INTO auditoria (empresa_id, usuario_id, usuario_nome,"
            " acao, detalhe, criado_em) VALUES (?, ?, ?, ?, ?, ?)",
            (empresa_id, usuario_id, (usuario_nome or "")[:120], acao,
             (detalhe or "")[:300], _iso(_agora())),
        )


def listar_auditoria(empresa_id, limite=100):
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT id, usuario_nome, acao, detalhe, criado_em"
            " FROM auditoria WHERE empresa_id = ?"
            " ORDER BY criado_em DESC, id DESC LIMIT ?",
            (empresa_id, limite),
        ).fetchall()
    return [dict(linha) for linha in linhas]


# ---------- Contabilidade terceirizada ----------
# O escritório é a empresa da sessão; cada cliente atendido é um
# registro próprio. Toda consulta filtra por empresa_id: um escritório
# nunca enxerga a carteira do outro.

TIPOS_OBRIGACAO = ("imposto", "folha", "fechamento", "declaracao", "outra")
PRIORIDADES_TAREFA = ("baixa", "normal", "alta")
# Checklist manual do fechamento mensal de cada cliente. Documentos,
# obrigações, honorário e tarefas entram como itens automáticos,
# calculados dos registros reais (ver contabilidade.py).
ITENS_FECHAMENTO_MANUAIS = (
    "lancamentos_conferidos",
    "impostos_calculados",
    "folha_fechada",
    "relatorios_enviados",
)


def criar_cliente_contabil(empresa_id, dados):
    agora = _iso(_agora())
    with conectar() as conexao:
        cursor = conexao.execute(
            "INSERT INTO clientes_contabeis (empresa_id, nome, documento,"
            " contato_email, regime, honorario_mensal,"
            " dia_vencimento_honorario, documentos_esperados, ativo,"
            " criado_em, atualizado_em)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (empresa_id, dados["nome"], dados.get("documento", ""),
             dados.get("contato_email", ""), dados.get("regime", ""),
             dados.get("honorario_mensal", 0),
             dados.get("dia_vencimento_honorario", 10),
             dados.get("documentos_esperados", ""), agora, agora),
        )
        return cursor.lastrowid


def listar_clientes_contabeis(empresa_id, somente_ativos=True):
    filtro = " AND ativo = 1" if somente_ativos else ""
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT * FROM clientes_contabeis"
            f" WHERE empresa_id = ?{filtro} ORDER BY nome",
            (empresa_id,),
        ).fetchall()
    return [dict(linha) for linha in linhas]


def buscar_cliente_contabil(empresa_id, cliente_id):
    with conectar() as conexao:
        linha = conexao.execute(
            "SELECT * FROM clientes_contabeis"
            " WHERE id = ? AND empresa_id = ?",
            (cliente_id, empresa_id),
        ).fetchone()
    return dict(linha) if linha else None


def atualizar_cliente_contabil(empresa_id, cliente_id, dados):
    campos = ("nome", "documento", "contato_email", "regime",
              "honorario_mensal", "dia_vencimento_honorario",
              "documentos_esperados", "ativo")
    conjuntos = [f"{campo} = ?" for campo in campos if campo in dados]
    if not conjuntos:
        return False
    valores = [dados[campo] for campo in campos if campo in dados]
    with conectar() as conexao:
        cursor = conexao.execute(
            "UPDATE clientes_contabeis SET " + ", ".join(conjuntos)
            + ", atualizado_em = ? WHERE id = ? AND empresa_id = ?",
            (*valores, _iso(_agora()), cliente_id, empresa_id),
        )
        return cursor.rowcount > 0


def excluir_cliente_contabil(empresa_id, cliente_id):
    """Apaga o cliente e tudo dele, só dentro do próprio escritório."""
    with conectar() as conexao:
        existe = conexao.execute(
            "SELECT id FROM clientes_contabeis"
            " WHERE id = ? AND empresa_id = ?",
            (cliente_id, empresa_id)).fetchone()
        if existe is None:
            return False
        for tabela in ("documentos_clientes", "obrigacoes_contabeis",
                       "fechamento_itens", "honorarios_contabeis",
                       "tarefas_contabeis"):
            conexao.execute(
                f"DELETE FROM {tabela}"
                " WHERE cliente_id = ? AND empresa_id = ?",
                (cliente_id, empresa_id))
        conexao.execute(
            "DELETE FROM clientes_contabeis"
            " WHERE id = ? AND empresa_id = ?",
            (cliente_id, empresa_id))
        return True


def registrar_documento_cliente(empresa_id, cliente_id, competencia,
                                tipo_documento, observacao, recebido_em,
                                registrado_por):
    with conectar() as conexao:
        cursor = conexao.execute(
            "INSERT INTO documentos_clientes (empresa_id, cliente_id,"
            " competencia, tipo_documento, observacao, recebido_em,"
            " registrado_por, criado_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (empresa_id, cliente_id, competencia, tipo_documento,
             observacao, recebido_em, registrado_por, _iso(_agora())),
        )
        return cursor.lastrowid


def listar_documentos_clientes(empresa_id, competencia=None,
                               cliente_id=None):
    condicoes = ["d.empresa_id = ?"]
    valores = [empresa_id]
    if competencia:
        condicoes.append("d.competencia = ?")
        valores.append(competencia)
    if cliente_id:
        condicoes.append("d.cliente_id = ?")
        valores.append(cliente_id)
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT d.*, c.nome AS cliente_nome, u.nome AS registrado_por_nome"
            " FROM documentos_clientes d"
            " JOIN clientes_contabeis c ON c.id = d.cliente_id"
            " LEFT JOIN usuarios u ON u.id = d.registrado_por"
            " WHERE " + " AND ".join(condicoes)
            + " ORDER BY d.recebido_em DESC, d.id DESC",
            valores,
        ).fetchall()
    return [dict(linha) for linha in linhas]


def excluir_documento_cliente(empresa_id, documento_id):
    with conectar() as conexao:
        cursor = conexao.execute(
            "DELETE FROM documentos_clientes"
            " WHERE id = ? AND empresa_id = ?",
            (documento_id, empresa_id))
        return cursor.rowcount > 0


def criar_obrigacao(empresa_id, cliente_id, titulo, tipo, competencia,
                    vencimento, responsavel_id=None):
    agora = _iso(_agora())
    with conectar() as conexao:
        cursor = conexao.execute(
            "INSERT INTO obrigacoes_contabeis (empresa_id, cliente_id,"
            " titulo, tipo, competencia, vencimento, status,"
            " responsavel_id, criado_em, atualizado_em)"
            " VALUES (?, ?, ?, ?, ?, ?, 'pendente', ?, ?, ?)",
            (empresa_id, cliente_id, titulo, tipo, competencia,
             vencimento, responsavel_id, agora, agora),
        )
        return cursor.lastrowid


def listar_obrigacoes(empresa_id, competencia=None, cliente_id=None):
    condicoes = ["o.empresa_id = ?"]
    valores = [empresa_id]
    if competencia:
        condicoes.append("o.competencia = ?")
        valores.append(competencia)
    if cliente_id:
        condicoes.append("o.cliente_id = ?")
        valores.append(cliente_id)
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT o.*, c.nome AS cliente_nome, u.nome AS responsavel_nome"
            " FROM obrigacoes_contabeis o"
            " JOIN clientes_contabeis c ON c.id = o.cliente_id"
            " LEFT JOIN usuarios u ON u.id = o.responsavel_id"
            " WHERE " + " AND ".join(condicoes)
            + " ORDER BY o.status = 'concluida', o.vencimento, o.id",
            valores,
        ).fetchall()
    return [dict(linha) for linha in linhas]


def atualizar_obrigacao(empresa_id, obrigacao_id, dados):
    conjuntos, valores = [], []
    for campo in ("titulo", "tipo", "competencia", "vencimento",
                  "responsavel_id"):
        if campo in dados:
            conjuntos.append(f"{campo} = ?")
            valores.append(dados[campo])
    if "status" in dados:
        conjuntos.append("status = ?")
        valores.append(dados["status"])
        conjuntos.append("concluida_em = ?")
        valores.append(_iso(_agora()) if dados["status"] == "concluida"
                       else None)
    if not conjuntos:
        return False
    with conectar() as conexao:
        cursor = conexao.execute(
            "UPDATE obrigacoes_contabeis SET " + ", ".join(conjuntos)
            + ", atualizado_em = ? WHERE id = ? AND empresa_id = ?",
            (*valores, _iso(_agora()), obrigacao_id, empresa_id))
        return cursor.rowcount > 0


def excluir_obrigacao(empresa_id, obrigacao_id):
    with conectar() as conexao:
        cursor = conexao.execute(
            "DELETE FROM obrigacoes_contabeis"
            " WHERE id = ? AND empresa_id = ?",
            (obrigacao_id, empresa_id))
        return cursor.rowcount > 0


def itens_fechamento_manuais(empresa_id, cliente_id, competencia):
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT item, concluido, concluido_em FROM fechamento_itens"
            " WHERE empresa_id = ? AND cliente_id = ? AND competencia = ?",
            (empresa_id, cliente_id, competencia)).fetchall()
    return {linha["item"]: dict(linha) for linha in linhas}


def definir_item_fechamento(empresa_id, cliente_id, competencia, item,
                            concluido, usuario_id):
    agora = _iso(_agora())
    with conectar() as conexao:
        conexao.execute(
            "INSERT INTO fechamento_itens (empresa_id, cliente_id,"
            " competencia, item, concluido, concluido_por, concluido_em)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(cliente_id, competencia, item) DO UPDATE SET"
            " concluido = excluded.concluido,"
            " concluido_por = excluded.concluido_por,"
            " concluido_em = excluded.concluido_em",
            (empresa_id, cliente_id, competencia, item,
             1 if concluido else 0, usuario_id if concluido else None,
             agora if concluido else None),
        )
    return True


def gerar_honorarios_competencia(empresa_id, competencia, vencimento_de):
    """Cria a cobrança do mês para quem tem honorário mensal definido.

    Quem já tem cobrança na competência não é duplicado. Devolve
    quantas cobranças foram criadas.
    """
    criados = 0
    agora = _iso(_agora())
    with conectar() as conexao:
        clientes = conexao.execute(
            "SELECT id, honorario_mensal, dia_vencimento_honorario"
            " FROM clientes_contabeis"
            " WHERE empresa_id = ? AND ativo = 1 AND honorario_mensal > 0",
            (empresa_id,)).fetchall()
        for cliente in clientes:
            cursor = conexao.execute(
                "INSERT OR IGNORE INTO honorarios_contabeis"
                " (empresa_id, cliente_id, competencia, valor, vencimento,"
                " criado_em, atualizado_em) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (empresa_id, cliente["id"], competencia,
                 cliente["honorario_mensal"],
                 vencimento_de(competencia,
                               cliente["dia_vencimento_honorario"]),
                 agora, agora),
            )
            criados += cursor.rowcount
    return criados


def criar_honorario(empresa_id, cliente_id, competencia, valor, vencimento):
    agora = _iso(_agora())
    with conectar() as conexao:
        cursor = conexao.execute(
            "INSERT INTO honorarios_contabeis (empresa_id, cliente_id,"
            " competencia, valor, vencimento, criado_em, atualizado_em)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(cliente_id, competencia) DO UPDATE SET"
            " valor = excluded.valor, vencimento = excluded.vencimento,"
            " atualizado_em = excluded.atualizado_em"
            " WHERE honorarios_contabeis.pago_em IS NULL",
            (empresa_id, cliente_id, competencia, valor, vencimento,
             agora, agora),
        )
        return cursor.rowcount > 0


def listar_honorarios(empresa_id, competencia=None, cliente_id=None):
    condicoes = ["h.empresa_id = ?"]
    valores = [empresa_id]
    if competencia:
        condicoes.append("h.competencia = ?")
        valores.append(competencia)
    if cliente_id:
        condicoes.append("h.cliente_id = ?")
        valores.append(cliente_id)
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT h.*, c.nome AS cliente_nome"
            " FROM honorarios_contabeis h"
            " JOIN clientes_contabeis c ON c.id = h.cliente_id"
            " WHERE " + " AND ".join(condicoes)
            + " ORDER BY h.pago_em IS NOT NULL, h.vencimento, c.nome",
            valores,
        ).fetchall()
    return [dict(linha) for linha in linhas]


def atualizar_honorario(empresa_id, honorario_id, dados):
    conjuntos, valores = [], []
    for campo in ("valor", "vencimento", "forma_pagamento"):
        if campo in dados:
            conjuntos.append(f"{campo} = ?")
            valores.append(dados[campo])
    if "pago" in dados:
        conjuntos.append("pago_em = ?")
        valores.append(dados.get("pago_em") or _iso(_agora())
                       if dados["pago"] else None)
    if not conjuntos:
        return False
    with conectar() as conexao:
        cursor = conexao.execute(
            "UPDATE honorarios_contabeis SET " + ", ".join(conjuntos)
            + ", atualizado_em = ? WHERE id = ? AND empresa_id = ?",
            (*valores, _iso(_agora()), honorario_id, empresa_id))
        return cursor.rowcount > 0


def excluir_honorario(empresa_id, honorario_id):
    with conectar() as conexao:
        cursor = conexao.execute(
            "DELETE FROM honorarios_contabeis"
            " WHERE id = ? AND empresa_id = ?",
            (honorario_id, empresa_id))
        return cursor.rowcount > 0


def criar_tarefa_contabil(empresa_id, cliente_id, titulo, prazo,
                          responsavel_id, prioridade, criada_por):
    agora = _iso(_agora())
    with conectar() as conexao:
        cursor = conexao.execute(
            "INSERT INTO tarefas_contabeis (empresa_id, cliente_id, titulo,"
            " responsavel_id, prazo, prioridade, status, criada_por,"
            " criado_em, atualizado_em)"
            " VALUES (?, ?, ?, ?, ?, ?, 'aberta', ?, ?, ?)",
            (empresa_id, cliente_id, titulo, responsavel_id, prazo,
             prioridade, criada_por, agora, agora),
        )
        return cursor.lastrowid


def listar_tarefas_contabeis(empresa_id, cliente_id=None,
                             somente_abertas=False):
    condicoes = ["t.empresa_id = ?"]
    valores = [empresa_id]
    if cliente_id:
        condicoes.append("t.cliente_id = ?")
        valores.append(cliente_id)
    if somente_abertas:
        condicoes.append("t.status = 'aberta'")
    with conectar() as conexao:
        linhas = conexao.execute(
            "SELECT t.*, c.nome AS cliente_nome, u.nome AS responsavel_nome"
            " FROM tarefas_contabeis t"
            " JOIN clientes_contabeis c ON c.id = t.cliente_id"
            " LEFT JOIN usuarios u ON u.id = t.responsavel_id"
            " WHERE " + " AND ".join(condicoes)
            + " ORDER BY t.status = 'concluida', t.prazo,"
            " CASE t.prioridade WHEN 'alta' THEN 0 WHEN 'normal' THEN 1"
            " ELSE 2 END, t.id",
            valores,
        ).fetchall()
    return [dict(linha) for linha in linhas]


def atualizar_tarefa_contabil(empresa_id, tarefa_id, dados):
    conjuntos, valores = [], []
    for campo in ("titulo", "prazo", "prioridade", "responsavel_id"):
        if campo in dados:
            conjuntos.append(f"{campo} = ?")
            valores.append(dados[campo])
    if "status" in dados:
        conjuntos.append("status = ?")
        valores.append(dados["status"])
        conjuntos.append("concluida_em = ?")
        valores.append(_iso(_agora()) if dados["status"] == "concluida"
                       else None)
    if not conjuntos:
        return False
    with conectar() as conexao:
        cursor = conexao.execute(
            "UPDATE tarefas_contabeis SET " + ", ".join(conjuntos)
            + ", atualizado_em = ? WHERE id = ? AND empresa_id = ?",
            (*valores, _iso(_agora()), tarefa_id, empresa_id))
        return cursor.rowcount > 0


def excluir_tarefa_contabil(empresa_id, tarefa_id):
    with conectar() as conexao:
        cursor = conexao.execute(
            "DELETE FROM tarefas_contabeis"
            " WHERE id = ? AND empresa_id = ?",
            (tarefa_id, empresa_id))
        return cursor.rowcount > 0


# ---------- Exportar todos os dados da empresa ----------

def exportar_dados_empresa(empresa_id):
    """Todos os dados da empresa, para o dono baixar uma cópia.

    Só colunas de negócio, sempre filtradas por empresa_id: nunca
    saem resumo de senha, token de sessão/convite/recuperação,
    segredo ou códigos da verificação em duas etapas, nem
    identificador do provedor de pagamento.
    """
    def consultar(conexao, sql, parametros=(empresa_id,)):
        return [dict(linha) for linha in
                conexao.execute(sql, parametros).fetchall()]

    with conectar() as conexao:
        empresa = conexao.execute(
            "SELECT id, nome, plano, criada_em FROM empresas"
            " WHERE id = ?", (empresa_id,)).fetchone()
        if empresa is None:
            return None
        assinatura = conexao.execute(
            "SELECT plano, status, origem, teste_fim_em,"
            " periodo_fim_em, desktop, criado_em, atualizado_em"
            " FROM assinaturas WHERE empresa_id = ?",
            (empresa_id,)).fetchone()
        relatorios = consultar(
            conexao,
            "SELECT r.id, u.nome AS gerado_por, r.modelo,"
            " r.modelo_nome, r.nome_arquivo, r.unidade,"
            " r.linhas_processadas, r.resultado_json, r.criado_em"
            " FROM relatorios r JOIN usuarios u ON u.id = r.usuario_id"
            " WHERE r.empresa_id = ? ORDER BY r.criado_em, r.id")
        for relatorio in relatorios:
            relatorio["resultado"] = json.loads(
                relatorio.pop("resultado_json"))
        agendamento = obter_agendamento(empresa_id)
        agendamento.pop("empresa_id", None)
        dados = {
            "empresa": dict(empresa),
            "assinatura": dict(assinatura) if assinatura else None,
            "usuarios": consultar(
                conexao,
                "SELECT id, nome, email, papel, ativo, criado_em"
                " FROM usuarios WHERE empresa_id = ?"
                " ORDER BY criado_em, id"),
            "convites_pendentes": consultar(
                conexao,
                "SELECT email, papel, criado_em, expira_em"
                " FROM convites WHERE empresa_id = ?"
                " AND usado_em IS NULL AND expira_em > ?"
                " ORDER BY criado_em",
                (empresa_id, _iso(_agora()))),
            "relatorios": relatorios,
            "metas": consultar(
                conexao,
                "SELECT id, modelo, indicador, valor_meta, criado_em,"
                " atualizado_em FROM metas WHERE empresa_id = ?"
                " ORDER BY modelo, indicador"),
            "agendamento_relatorio": agendamento,
            "auditoria": consultar(
                conexao,
                "SELECT usuario_nome, acao, detalhe, criado_em"
                " FROM auditoria WHERE empresa_id = ?"
                " ORDER BY criado_em, id"),
            "acessos": consultar(
                conexao,
                "SELECT usuario_nome, evento, criado_em"
                " FROM acessos_conta WHERE empresa_id = ?"
                " ORDER BY criado_em, id"),
            "contabilidade": {
                "clientes": consultar(
                    conexao,
                    "SELECT id, nome, documento, contato_email, regime,"
                    " honorario_mensal, dia_vencimento_honorario,"
                    " documentos_esperados, ativo, criado_em,"
                    " atualizado_em FROM clientes_contabeis"
                    " WHERE empresa_id = ? ORDER BY nome, id"),
                "documentos": consultar(
                    conexao,
                    "SELECT id, cliente_id, competencia,"
                    " tipo_documento, observacao, recebido_em, criado_em"
                    " FROM documentos_clientes WHERE empresa_id = ?"
                    " ORDER BY recebido_em, id"),
                "obrigacoes": consultar(
                    conexao,
                    "SELECT id, cliente_id, titulo, tipo, competencia,"
                    " vencimento, status, responsavel_id, concluida_em,"
                    " criado_em, atualizado_em"
                    " FROM obrigacoes_contabeis WHERE empresa_id = ?"
                    " ORDER BY vencimento, id"),
                "fechamento_itens": consultar(
                    conexao,
                    "SELECT cliente_id, competencia, item, concluido,"
                    " concluido_em FROM fechamento_itens"
                    " WHERE empresa_id = ?"
                    " ORDER BY competencia, cliente_id, item"),
                "honorarios": consultar(
                    conexao,
                    "SELECT id, cliente_id, competencia, valor,"
                    " vencimento, pago_em, forma_pagamento, criado_em,"
                    " atualizado_em FROM honorarios_contabeis"
                    " WHERE empresa_id = ? ORDER BY competencia, id"),
                "tarefas": consultar(
                    conexao,
                    "SELECT id, cliente_id, titulo, responsavel_id,"
                    " prazo, prioridade, status, concluida_em,"
                    " criado_em, atualizado_em"
                    " FROM tarefas_contabeis WHERE empresa_id = ?"
                    " ORDER BY prazo, id"),
            },
        }
    return dados
