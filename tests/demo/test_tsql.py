import sqlite3

import pytest

from src.infrastructure.demo.tsql import Untranslatable, referenced_databases, translate


def sql_of(sql, params=()):
    return translate(sql, params)


def test_top_literal_vira_limit_e_remove_schema_dbo():
    assert sql_of("SELECT TOP 10 * FROM dbo.TB_X") == ("SELECT * FROM TB_X LIMIT 10", ())


def test_top_parametro_move_parametro_para_o_fim():
    sql, params = translate("SELECT TOP (?) a FROM TB_X WHERE b = ?", (5, "z"))
    assert sql == "SELECT a FROM TB_X WHERE b = ? LIMIT ?"
    assert params == ("z", 5)


def test_top_sem_parenteses_e_distinct():
    sql, params = translate("SELECT DISTINCT TOP ? a FROM TB_X;", [3])
    assert sql == "SELECT DISTINCT a FROM TB_X LIMIT ?"
    assert params == (3,)


def test_interrogacao_dentro_de_string_nao_conta_como_parametro():
    sql, params = translate("SELECT TOP (?) a FROM T WHERE c = '?' AND b = ?", (7, "z"))
    assert sql == "SELECT a FROM T WHERE c = '?' AND b = ? LIMIT ?"
    assert params == ("z", 7)


def test_top_em_subconsulta_nao_traduzivel():
    with pytest.raises(Untranslatable):
        translate("SELECT a FROM (SELECT TOP 1 a FROM T) x", ())


@pytest.mark.parametrize("fn", ["GETDATE()", "SYSDATETIME()"])
def test_getdate(fn):
    assert sql_of(f"SELECT {fn}")[0] == "SELECT datetime('now','localtime')"


def test_cast_getdate_as_date():
    assert sql_of("SELECT CAST(GETDATE() AS DATE)")[0] == "SELECT date('now','localtime')"


def test_isnull_e_len():
    assert sql_of("SELECT ISNULL(a, 0), LEN(b) FROM T")[0] == "SELECT IFNULL(a, 0), LENGTH(b) FROM T"


def test_nolock_e_colchetes():
    assert sql_of("SELECT * FROM [dbo].[TB_X] WITH (NOLOCK)")[0] == "SELECT * FROM TB_X"


def test_nolock_com_alias():
    assert sql_of("SELECT * FROM TB_X t WITH (NOLOCK) WHERE t.ID = 1")[0] == (
        "SELECT * FROM TB_X t WHERE t.ID = 1"
    )


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM DB_CHATBOT..TB_X",
        "SELECT * FROM DB_CHATBOT.dbo.TB_X",
        "SELECT * FROM [DB_CHATBOT].[dbo].[TB_X]",
        "SELECT * FROM DB_CHATBOT.outro.TB_X",
    ],
)
def test_tres_partes(sql):
    assert translate(sql, ())[0] == "SELECT * FROM DB_CHATBOT.TB_X"
    assert referenced_databases(sql) == {"DB_CHATBOT"}


def test_referenced_databases_ignora_dbo_e_alias():
    assert referenced_databases("SELECT t.ID FROM dbo.TB_X t") == set()
    assert referenced_databases("SELECT * FROM twilio.TB_NUMEROS") == set()


def test_referenced_databases_varios():
    sql = "SELECT * FROM A..T1 JOIN [B].[dbo].[T2] ON 1=1"
    assert referenced_databases(sql) == {"A", "B"}


def test_schema_nao_dbo_de_duas_partes_fica_intacto():
    assert translate("SELECT * FROM twilio.TB_NUMEROS", ())[0] == "SELECT * FROM twilio.TB_NUMEROS"


def test_dateadd_getdate():
    assert sql_of("SELECT DATEADD(DAY, -7, GETDATE())")[0] == (
        "SELECT datetime('now','localtime','-7 days')"
    )


def test_dateadd_expressao_qualquer():
    assert sql_of("SELECT DATEADD(MONTH, 1, a) FROM T")[0] == "SELECT datetime(a, '+1 months') FROM T"


def test_dateadd_quantidade_nao_literal():
    with pytest.raises(Untranslatable):
        translate("SELECT DATEADD(DAY, ?, a) FROM T", (1,))


def test_datediff_day():
    assert sql_of("SELECT DATEDIFF(DAY, a, b) FROM T")[0] == (
        "SELECT CAST(-(julianday(date(a)) - julianday(date(b))) AS INTEGER) FROM T"
    )


def test_datediff_unidade_nao_suportada():
    with pytest.raises(Untranslatable):
        translate("SELECT DATEDIFF(MONTH, a, b)", ())


def test_funcoes_aninhadas():
    assert sql_of("SELECT DATEDIFF(DAY, a, ISNULL(b, GETDATE()))")[0] == (
        "SELECT CAST(-(julianday(date(a)) - julianday(date(IFNULL(b, datetime('now','localtime'))))) AS INTEGER)"
    )


def test_convert_data_brasileira():
    assert sql_of("SELECT CONVERT(VARCHAR(10), a, 103) FROM T")[0] == (
        "SELECT strftime('%d/%m/%Y', a) FROM T"
    )


def test_convert_estilo_desconhecido():
    with pytest.raises(Untranslatable):
        translate("SELECT CONVERT(VARCHAR(10), a, 999)", ())


def test_alias_entre_colchetes():
    assert sql_of("SELECT 1 AS [Nome Coluna]")[0] == 'SELECT 1 AS "Nome Coluna"'


def test_strings_nao_sao_alteradas():
    sql = "SELECT 'GETDATE() dbo.X [a] #t' AS c, N'ISNULL(x)' FROM T"
    assert translate(sql, ())[0] == "SELECT 'GETDATE() dbo.X [a] #t' AS c, 'ISNULL(x)' FROM T"


@pytest.mark.parametrize(
    "sql",
    [
        "MERGE INTO T USING S ON 1=1 WHEN MATCHED THEN DELETE;",
        "INSERT INTO T (a) OUTPUT INSERTED.ID VALUES (1)",
        "SELECT * FROM #temp",
        "SELECT * FROM T CROSS APPLY F(T.a)",
        "EXEC sp_x 1",
        "EXECUTE sp_x 1",
    ],
)
def test_nao_traduzivel(sql):
    with pytest.raises(Untranslatable):
        translate(sql, ())


def run(sql, params=()):
    """Traduz e executa no SQLite; devolve as linhas."""
    out_sql, out_params = translate(sql, params)
    return sqlite3.connect(":memory:").execute(out_sql, out_params).fetchall()


def test_datediff_executa_com_parametros_na_ordem():
    assert run("SELECT DATEDIFF(DAY, ?, ?)", ("2026-01-01", "2026-01-10")) == [(9,)]


def test_datediff_usa_fronteira_de_dia_como_tsql():
    assert run("SELECT DATEDIFF(DAY, ?, ?)", ("2026-01-01 23:00", "2026-01-02 01:00")) == [(1,)]


def test_cast_as_date_executa():
    assert run("SELECT CAST(? AS DATE)", ("2026-03-04 10:11:12",)) == [("2026-03-04",)]
    assert run("SELECT CAST(DATEADD(DAY, -1, ?) AS DATE)", ("2026-03-04 10:00",)) == [("2026-03-03",)]


def test_cast_as_date_em_where_com_parametro():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE T (DATA_ENVIO TEXT)")
    conn.execute("INSERT INTO T VALUES ('2026-03-04 10:11:12'), ('2026-03-05 00:00:00')")
    sql, params = translate("SELECT COUNT(*) FROM dbo.T WHERE CAST(DATA_ENVIO AS DATE) = ?", ("2026-03-04",))
    assert conn.execute(sql, params).fetchall() == [(1,)]


def test_cast_as_datetime_executa():
    assert run("SELECT CAST(? AS DATETIME2)", ("2026-03-04T10:11:12",)) == [("2026-03-04 10:11:12",)]


def test_cast_outros_tipos_ficam_e_time_nao_traduz():
    assert translate("SELECT CAST(a AS VARCHAR(10))", ())[0] == "SELECT CAST(a AS VARCHAR(10))"
    with pytest.raises(Untranslatable):
        translate("SELECT CAST(a AS TIME)", ())


def test_comentario_de_linha_nao_engole_limit():
    assert run("SELECT TOP 5 1 AS a -- ultimo") == [(1,)]
    assert translate("SELECT TOP 5 a FROM T -- ultimo", ())[0] == "SELECT a FROM T LIMIT 5"


def test_aspa_em_comentario_nao_quebra_parametros():
    sql = "SELECT ? AS a -- don't\n, ? AS b"
    assert run(sql, (1, 2)) == [(1, 2)]


def test_comentario_de_bloco_e_string_com_marcador():
    assert run("SELECT /* x ? ' */ '--nao' AS a, ? AS b", (7,)) == [("--nao", 7)]


def test_sysutcdatetime_executa():
    sql, _ = translate("SELECT SYSUTCDATETIME()", ())
    assert sql == "SELECT datetime('now')"
    assert sqlite3.connect(":memory:").execute(sql).fetchone()[0][:2] == "20"


def test_dateadd_sobre_sysutcdatetime_executa():
    sql, _ = translate("SELECT DATEADD(MINUTE, 15, SYSUTCDATETIME())", ())
    assert sqlite3.connect(":memory:").execute(sql).fetchone()[0] > "2000"


def test_collate_bin2_e_removido_e_executa():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE U (USERNAME TEXT, PASSWORD TEXT)")
    conn.execute("INSERT INTO U VALUES ('a', 'Abc'), ('b', 'abc')")
    sql, params = translate(
        "SELECT USERNAME FROM U WHERE PASSWORD COLLATE Latin1_General_BIN2 = ?", ("Abc",)
    )
    assert "COLLATE" not in sql.upper()
    assert conn.execute(sql, params).fetchall() == [("a",)]


def test_collate_ci_vira_nocase_e_outras_nao_traduzem():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE U (N TEXT)")
    conn.execute("INSERT INTO U VALUES ('Abc')")
    sql, params = translate("SELECT N FROM U WHERE N COLLATE Latin1_General_CI_AI = ?", ("abc",))
    assert conn.execute(sql, params).fetchall() == [("Abc",)]
    with pytest.raises(Untranslatable):
        translate("SELECT N FROM U WHERE N COLLATE Latin1_General_AS = ?", ("x",))


def test_delete_sem_from_executa():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE T (ID INTEGER, NM TEXT)")
    conn.execute("INSERT INTO T VALUES (1, 'a'), (2, 'b')")
    sql, params = translate("DELETE db.dbo.T WHERE ID = ? AND NM = ?", (1, "a"))
    assert sql.startswith("DELETE FROM ")
    assert translate("DELETE FROM dbo.T WHERE ID = 1", ())[0] == "DELETE FROM T WHERE ID = 1"
    conn.execute("ATTACH DATABASE ':memory:' AS db")
    conn.execute("CREATE TABLE db.T (ID INTEGER, NM TEXT)")
    conn.execute("INSERT INTO db.T VALUES (1, 'a'), (2, 'b')")
    conn.execute(sql, params)
    assert conn.execute("SELECT ID FROM db.T").fetchall() == [(2,)]


def test_coluna_reservada_entre_colchetes_fica_com_aspas_e_executa():
    conn = sqlite3.connect(":memory:")
    conn.execute('CREATE TABLE W (ID TEXT, "TO" TEXT)')
    sql, params = translate("INSERT INTO dbo.W (ID, [TO]) VALUES (?, ?)", ("1", "5511900000000"))
    conn.execute(sql, params)
    assert conn.execute('SELECT "TO" FROM W').fetchall() == [("5511900000000",)]
    assert translate("SELECT [ID] FROM W", ())[0] == "SELECT ID FROM W"
