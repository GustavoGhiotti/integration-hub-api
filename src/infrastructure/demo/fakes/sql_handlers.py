# PROJETO — reescrever por projeto
"""Handlers de queries T-SQL do hub sem traducao generica (nao sao `EXEC`).

Cada handler casa um trecho do SQL de producao e fala com o SQLite do demo. O que e
generico (SYSUTCDATETIME, COLLATE, DELETE sem FROM, `[TO]`) fica no tradutor (`tsql.py`).
"""
import re
import sqlite3
from datetime import date, datetime

from ..errors import DemoNotCovered
from ..handlers import handler
from ..tsql import translate


def _linhas(cur: sqlite3.Cursor) -> list[dict]:
    colunas = [c[0] for c in cur.description]
    return [dict(zip(colunas, r)) for r in cur.fetchall()]


def _texto(v):
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    return v


# ------------------------------------------------------------ autenticacao
# No SQL Server estas colunas sao criptografadas (OPEN SYMMETRIC KEY / DecryptByKey);
# no demo ficam em texto puro.
@handler("from [apiacme].[tb_usuario]")
def _consultar_usuario(conn, sql, params):
    cur = conn.execute(
        "SELECT ID, USERNAME, PASSWORD, ROTAS_PERMITIDAS, PROVEDOR, ATIVO, ID_USUARIO_COLLECTSYS, DT_REGISTRO "
        "FROM APIAcme.TB_USUARIO WHERE USERNAME = ? AND PASSWORD = ?",
        tuple(params),
    )
    return _linhas(cur)


@handler("from tb_token_usuario")
def _obter_token_usuario(conn, sql, params):
    cur = conn.execute("SELECT USUARIO, SENHA FROM TB_TOKEN_USUARIO WHERE TOKEN_KEY = ? LIMIT 1", tuple(params))
    return _linhas(cur)


@handler("insert into tb_recuperacao_senha")
def _salvar_token_recuperacao(conn, sql, params):
    usuario_id, token_hash = params
    cur = conn.execute(
        "INSERT INTO TB_RECUPERACAO_SENHA (USUARIO_ID, TOKEN_HASH, EXPIRA_EM) "
        "VALUES (?, ?, datetime('now', '+15 minutes'))",
        (usuario_id, token_hash),
    )
    return cur.rowcount


# ------------------------------------------------------ controle de envios
@handler("from information_schema.columns")
def _colunas_da_tabela(conn, sql, params):
    esquema, tabela = params
    if not re.fullmatch(r"\w+", str(tabela)) or not re.fullmatch(r"\w+", str(esquema)):
        raise DemoNotCovered(f"INFORMATION_SCHEMA com nome invalido: {esquema}.{tabela}")
    # `dbo` e o proprio banco da conexao (main); outro schema e um arquivo ligado (ATTACH).
    alvo = "main" if str(esquema).lower() == "dbo" else str(esquema)
    return [{"COLUMN_NAME": r[1]} for r in conn.execute(f"PRAGMA {alvo}.table_info({tabela})")]


@handler("update dbo.tb_controle_envios_numero")
def _recontar_envios(conn, sql, params):
    provedor, numero = params
    cur = conn.execute(
        "UPDATE TB_CONTROLE_ENVIOS_NUMERO "
        "SET QTD_ENVIOS = (SELECT COUNT(*) FROM TB_CONTROLE_ENVIOS_NUMERO c "
        "                  WHERE c.PROVEDOR = TB_CONTROLE_ENVIOS_NUMERO.PROVEDOR "
        "                    AND c.NUMERO = TB_CONTROLE_ENVIOS_NUMERO.NUMERO "
        "                    AND c.DATA_REFERENCIA = TB_CONTROLE_ENVIOS_NUMERO.DATA_REFERENCIA), "
        "    DT_ATUALIZACAO = datetime('now','localtime') "
        "WHERE PROVEDOR = ? AND NUMERO = ? AND DATA_REFERENCIA = date('now','localtime')",
        (provedor, numero),
    )
    return cur.rowcount


# ------------------------------------------------------ templates (Twilio)
_CAMPOS_TEMPLATE = (
    "SID_TEMPLATE", "NOME_TEMPLATE", "LINGUA", "CRIADO_EM", "VARIAVEIS", "TIPOS", "CORPOS", "ACOES",
    "MEDIA", "TITULOS", "SUBTITULOS", "STATUS_APROVACAO", "MOTIVO_REJEICAO", "DATA_APROVACAO",
)


@handler("merge twilio.tb_templates")
def _salvar_ou_atualizar_template(conn, sql, params):
    """MERGE de `TemplateRepository.salvar_ou_atualizar`: 14 valores para o UPDATE e 14 para o INSERT."""
    if len(params) != 2 * len(_CAMPOS_TEMPLATE):
        raise DemoNotCovered("MERGE de templates com parametros inesperados")
    valores = [_texto(v) for v in params[len(_CAMPOS_TEMPLATE):]]
    existe = conn.execute("SELECT 1 FROM twilio.TB_TEMPLATES WHERE SID_TEMPLATE = ?", (valores[0],)).fetchone()
    if existe:
        sets = ", ".join(f"{c} = ?" for c in _CAMPOS_TEMPLATE[1:])
        cur = conn.execute(f"UPDATE twilio.TB_TEMPLATES SET {sets} WHERE SID_TEMPLATE = ?", (*valores[1:], valores[0]))
    else:
        marcas = ", ".join("?" for _ in _CAMPOS_TEMPLATE)
        cur = conn.execute(
            f"INSERT INTO twilio.TB_TEMPLATES ({', '.join(_CAMPOS_TEMPLATE)}) VALUES ({marcas})", valores
        )
    return cur.rowcount


# --------------------------------------------- templates (Meta): OUTPUT INSERTED
_OUTPUT = re.compile(r"\bOUTPUT\s+INSERTED\.(\w+)", re.IGNORECASE)


@handler("output inserted.")
def _insert_com_output(conn, sql, params):
    """`INSERT ... OUTPUT INSERTED.<chave> VALUES (...)`: insere e devolve a chave gerada."""
    achado = _OUTPUT.search(sql)
    if not re.match(r"\s*INSERT\s+INTO\b", sql, re.IGNORECASE) or not achado:
        raise DemoNotCovered(f"OUTPUT INSERTED fora de um INSERT simples. Query: {sql}")
    sem_output = sql[: achado.start()] + sql[achado.end():]
    tsql, tparams = translate(sem_output, params)
    cur = conn.execute(tsql, tparams)
    return [{achado.group(1): cur.lastrowid}]
