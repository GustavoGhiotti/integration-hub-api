import sqlite3

import pyodbc
import pytest

from src.infrastructure.demo import handlers
from src.infrastructure.demo.errors import DemoDatabaseError, DemoNotCovered
from src.infrastructure.demo.handlers import clear_handlers, handler
from src.infrastructure.demo.settings import demo_dir, is_demo
from src.infrastructure.demo.sqlite_backend import connect_demo


@pytest.fixture(autouse=True)
def demo_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_DIR", str(tmp_path))
    clear_handlers()
    yield tmp_path
    clear_handlers()


def _seed(db, sql, rows=()):
    path = demo_dir() / f"{db}.sqlite3"
    con = sqlite3.connect(path)
    con.execute(sql)
    for r in rows:
        con.execute("INSERT INTO TB VALUES (?, ?)", r)
    con.commit()
    con.close()


def test_settings(monkeypatch, tmp_path):
    monkeypatch.delenv("DEMO_MODE", raising=False)
    assert is_demo() is False
    monkeypatch.setenv("DEMO_MODE", "true")
    assert is_demo() is True
    assert demo_dir() == tmp_path
    monkeypatch.delenv("DEMO_DIR")
    assert demo_dir().parts[-2:] == ("runtime", "demo")


def test_select_traduzido_retorna_description_e_linhas():
    _seed("DB_A", "CREATE TABLE TB (id INT, nome TEXT)", [(1, "a"), (2, "b")])
    conn = connect_demo("DB_A")
    cur = conn.cursor()
    cur.execute("SELECT TOP (?) id, nome FROM dbo.TB ORDER BY id", (1,))
    assert [d[0] for d in cur.description] == ["id", "nome"]
    assert all(len(d) == 7 for d in cur.description)
    assert cur.fetchall() == [(1, "a")]
    cur.execute("SELECT id FROM DB_A.dbo.TB ORDER BY id")  # banco da propria conexao
    assert cur.fetchone() == (1,)
    assert cur.nextset() is False


def test_handler_tem_prioridade_sobre_traducao():
    @handler("FROM TB")
    def h(conn, sql, params):
        return [{"x": params[0]}]

    cur = connect_demo("DB_A").cursor()
    cur.execute("SELECT * FROM TB WHERE a = ?", (7,))
    assert cur.description[0][0] == "x"
    assert cur.fetchall() == [(7,)]


def test_handler_int_vira_rowcount_e_lista_vazia():
    handler("DELETE FROM X")(lambda c, s, p: 3)
    handler("SELECT FROM Y")(lambda c, s, p: [])
    cur = connect_demo("DB_A").cursor()
    cur.execute("DELETE FROM X")
    assert cur.rowcount == 3
    cur.execute("SELECT FROM Y")
    assert cur.description == () and cur.fetchall() == []


def test_exec_procedure_chama_handler():
    chamadas = []

    @handler("sp_enviar")
    def h(conn, sql, params):
        chamadas.append(params)
        return 1

    cur = connect_demo("DB_A").cursor()
    cur.execute("EXEC dbo.SP_ENVIAR ?, ?", (1, 2))
    assert chamadas == [(1, 2)] and cur.rowcount == 1


def test_query_sem_cobertura_levanta_demo_not_covered():
    cur = connect_demo("DB_A").cursor()
    sql = "EXEC dbo.sp_desconhecida ?"
    with pytest.raises(DemoNotCovered) as exc:
        cur.execute(sql, (1,))
    assert sql in str(exc.value)


def test_erro_sqlite_vira_pyodbc_error():
    cur = connect_demo("DB_A").cursor()
    with pytest.raises(pyodbc.Error):
        cur.execute("SELECT * FROM tabela_inexistente")
    assert issubclass(DemoDatabaseError, pyodbc.Error)


def test_attach_por_banco():
    _seed("DB_A", "CREATE TABLE TB (id INT, nome TEXT)", [(1, "a")])
    _seed("DB_B", "CREATE TABLE OUTRA (id INT)")
    conn = connect_demo("DB_B")
    cur = conn.cursor()
    cur.execute("SELECT nome FROM DB_A..TB")
    assert cur.fetchall() == [("a",)]
    cur.execute("SELECT COUNT(*) FROM DB_A..TB")  # segundo uso: sem novo ATTACH
    assert cur.fetchall() == [(1,)]


def test_with_cursor_funciona():
    _seed("DB_A", "CREATE TABLE TB (id INT, nome TEXT)")
    conn = connect_demo("DB_A")
    with conn.cursor() as cur:
        cur.fast_executemany = True
        cur.executemany("INSERT INTO TB VALUES (?, ?)", [(1, "a"), (2, "b")])
        assert cur.rowcount == 2
        conn.commit()
        cur.execute("SELECT COUNT(*) FROM TB")
        assert cur.fetchall() == [(2,)]
    conn.close()


def test_rollback_desfaz_escrita_nao_commitada():
    _seed("DB_A", "CREATE TABLE TB (id INT, nome TEXT)")
    conn = connect_demo("DB_A")
    cur = conn.cursor()
    cur.execute("INSERT INTO TB VALUES (?, ?)", (1, "a"))
    assert cur.rowcount == 1
    conn.rollback()
    cur.execute("SELECT COUNT(*) FROM TB")
    assert cur.fetchall() == [(0,)]
    cur.execute("INSERT INTO TB VALUES (?, ?)", (1, "a"))
    conn.commit()
    conn.close()
    cur = connect_demo("DB_A").cursor()
    cur.execute("SELECT COUNT(*) FROM TB")
    assert cur.fetchall() == [(1,)]


def test_escrita_nao_commitada_visivel_pelo_nome_qualificado():
    _seed("DB_A", "CREATE TABLE TB (id INT, nome TEXT)")
    conn = connect_demo("DB_A")
    cur = conn.cursor()
    cur.execute("INSERT INTO TB VALUES (?, ?)", (1, "a"))
    cur.execute("SELECT COUNT(*) FROM DB_A.dbo.TB")
    assert cur.fetchall() == [(1,)]


def test_transacao_mistura_nome_simples_e_qualificado():
    _seed("DB_A", "CREATE TABLE TB (id INT, nome TEXT)")
    conn = connect_demo("DB_A")
    cur = conn.cursor()
    cur.execute("INSERT INTO TB VALUES (?, ?)", (1, "a"))
    cur.execute("INSERT INTO DB_A..TB VALUES (?, ?)", (2, "b"))
    conn.rollback()
    cur.execute("SELECT COUNT(*) FROM TB")
    assert cur.fetchall() == [(0,)]
    cur.execute("INSERT INTO TB VALUES (?, ?)", (1, "a"))
    cur.execute("INSERT INTO DB_A..TB VALUES (?, ?)", (2, "b"))
    conn.commit()
    conn.close()
    cur = connect_demo("DB_A").cursor()
    cur.execute("SELECT id FROM TB ORDER BY id")
    assert cur.fetchall() == [(1,), (2,)]


def test_banco_novo_dentro_de_transacao_erra_claramente():
    _seed("DB_A", "CREATE TABLE TB (id INT, nome TEXT)")
    conn = connect_demo("DB_A")
    cur = conn.cursor()
    cur.execute("INSERT INTO TB VALUES (?, ?)", (1, "a"))
    with pytest.raises(DemoDatabaseError, match="DB_NOVO"):
        cur.execute("SELECT * FROM DB_NOVO..T")


def test_handler_de_procedure_casa_pelo_nome_inteiro():
    chamadas = []
    handler("sp_x")(lambda c, s, p: chamadas.append(s) or 1)
    cur = connect_demo("DB_A").cursor()
    cur.execute("EXEC [dbo].[SP_X] ?", (1,))
    cur.execute("  /* c */ EXECUTE sp_x")
    assert len(chamadas) == 2
    with pytest.raises(DemoNotCovered):
        cur.execute("EXEC sp_x_log ?", (1,))
    with pytest.raises(DemoDatabaseError):
        cur.execute("SELECT 'sp_x' FROM nada")
    assert len(chamadas) == 2
