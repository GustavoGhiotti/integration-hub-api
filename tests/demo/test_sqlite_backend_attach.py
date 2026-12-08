"""Anexo sob demanda de bancos/schemas e parametros escalares (limite de 10 ATTACH do SQLite)."""
import sqlite3

import pytest

from src.infrastructure.demo.errors import DemoDatabaseError
from src.infrastructure.demo.handlers import clear_handlers, handler
from src.infrastructure.demo.settings import demo_dir
from src.infrastructure.demo.sqlite_backend import connect_demo


@pytest.fixture(autouse=True)
def demo_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_DIR", str(tmp_path))
    clear_handlers()
    yield tmp_path
    clear_handlers()


def _make(db, table="TB", rows=((1, "a"),)):
    con = sqlite3.connect(demo_dir() / f"{db}.sqlite3")
    con.execute(f"CREATE TABLE {table} (id INT, nome TEXT)")
    con.executemany(f"INSERT INTO {table} VALUES (?, ?)", rows)
    con.commit()
    con.close()


def test_mais_de_dez_arquivos_nao_estoura_o_limite_do_sqlite():
    for i in range(14):
        _make(f"DB_{i}")
    cur = connect_demo("DB_0").cursor()
    cur.execute("SELECT nome FROM TB")
    assert cur.fetchall() == [("a",)]
    cur.execute("SELECT nome FROM DB_13..TB")
    assert cur.fetchall() == [("a",)]


def test_schema_de_duas_partes_liga_o_arquivo_pelo_nome():
    _make("DB_CHATBOT")
    _make("msg", "TB_CARTEIRA", [(7, "x")])
    cur = connect_demo("DB_CHATBOT").cursor()
    cur.execute("SELECT id FROM msg.TB_CARTEIRA WITH (NOLOCK) WHERE id = ?", (7,))
    assert cur.fetchall() == [(7,)]


def test_schema_ignora_maiusculas_e_nao_liga_duas_vezes():
    _make("DB_DESENVOLVIMENTO")
    _make("APIAcme", "TB_USUARIO", [(1, "u")])
    cur = connect_demo("DB_DESENVOLVIMENTO").cursor()
    cur.execute("SELECT nome FROM APIAcme.TB_USUARIO")
    cur.execute("SELECT nome FROM [APIACME].[TB_USUARIO]")
    assert cur.fetchall() == [("u",)]


def test_alias_nao_vira_banco():
    _make("DB_A")
    cur = connect_demo("DB_A").cursor()
    cur.execute("SELECT t.nome FROM TB t")
    assert cur.fetchall() == [("a",)]
    assert not (demo_dir() / "t.sqlite3").exists()


def test_handler_recebe_bancos_citados_ja_ligados():
    _make("DB_DESENVOLVIMENTO")
    _make("APIAcme", "TB_USUARIO", [(1, "u")])

    @handler("from [apiacme].[tb_usuario]")
    def h(conn, sql, params):
        return [{"nome": r[0]} for r in conn.execute("SELECT nome FROM APIAcme.TB_USUARIO")]

    cur = connect_demo("DB_DESENVOLVIMENTO").cursor()
    cur.execute("OPEN KEY; SELECT 1 FROM [APIAcme].[TB_USUARIO]")
    assert cur.fetchall() == [("u",)]


def test_parametro_escalar_como_no_pyodbc():
    _make("DB_A", rows=[(5, "cinco"), (0, "zero")])
    cur = connect_demo("DB_A").cursor()
    cur.execute("SELECT nome FROM TB WHERE id = ?", 5)
    assert cur.fetchall() == [("cinco",)]
    cur.execute("SELECT nome FROM TB WHERE id = ?", 0)
    assert cur.fetchall() == [("zero",)]
    cur.execute("SELECT id FROM TB WHERE nome = ?", "cinco")
    assert cur.fetchall() == [(5,)]


def test_banco_novo_em_transacao_continua_errando():
    _make("DB_A")
    _make("DB_B", "TB_CARTEIRA")
    cur = connect_demo("DB_A").cursor()
    cur.execute("INSERT INTO TB VALUES (?, ?)", (2, "b"))
    with pytest.raises(DemoDatabaseError, match="DB_B"):
        cur.execute("SELECT * FROM DB_B..TB_CARTEIRA")


def test_schemas_do_banco_ligados_no_connect_e_so_os_que_existem():
    _make("DB_CHATBOT")
    _make("twilio", "TB_T", [(1, "t")])
    _make("msg", "TB_M", [(2, "m")])  # infobip/sinch/whatsapp nao existem: ignorados
    con = connect_demo("DB_CHATBOT")
    assert con._attached == {"db_chatbot", "twilio", "msg"}


def test_transacao_escreve_tabela_local_depois_schema_e_commita():
    _make("DB_CHATBOT")
    _make("twilio", "TB_T", [(1, "t")])
    con = connect_demo("DB_CHATBOT")
    cur = con.cursor()
    cur.execute("INSERT INTO TB VALUES (?, ?)", (2, "b"))
    cur.execute("INSERT INTO twilio.TB_T VALUES (?, ?)", (9, "z"))
    con.commit()
    con.close()
    for db, tb, esperado in (("DB_CHATBOT", "TB", 2), ("twilio", "TB_T", 2)):
        c = sqlite3.connect(demo_dir() / f"{db}.sqlite3")
        assert c.execute(f"SELECT COUNT(*) FROM {tb}").fetchone()[0] == esperado
        c.close()


def test_alias_igual_a_schema_em_transacao_nao_quebra():
    _make("DB_CHATBOT")
    _make("msg", "TB_M")
    cur = connect_demo("DB_CHATBOT").cursor()
    cur.execute("INSERT INTO TB VALUES (?, ?)", (2, "b"))
    cur.execute("SELECT msg.nome FROM TB msg WHERE msg.id = ?", (2,))
    assert cur.fetchall() == [("b",)]
