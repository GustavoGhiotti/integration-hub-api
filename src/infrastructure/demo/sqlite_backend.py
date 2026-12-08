# KIT — copiar como está
"""Conexao demo sobre SQLite que imita o subconjunto de pyodbc usado pelo projeto."""
import re
import sqlite3

from .errors import DemoDatabaseError, DemoNotCovered
from .handlers import find_handler
from .projeto import SCHEMAS_POR_BANCO
from .settings import demo_dir
from .tsql import Untranslatable, referenced_databases, translate

_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _db_path(database: str) -> str:
    if not _NAME.match(database):
        raise DemoDatabaseError(f"Nome de banco invalido: {database!r}")
    return str(demo_dir() / f"{database}.sqlite3")


def _existing_files() -> dict:
    """{nome em minusculas: nome do arquivo} dos bancos que existem na pasta demo."""
    return {p.stem.lower(): p.stem for p in demo_dir().glob("*.sqlite3") if _NAME.match(p.stem)}


def _params(params) -> tuple:
    """Como o pyodbc: aceita sequencia, ou um valor unico (str, int, 0...)."""
    if params is None:
        return ()
    if isinstance(params, (list, tuple)):
        return tuple(params)
    return (params,)


class DemoCursor:
    def __init__(self, conn: "DemoConnection"):
        self._conn = conn
        self._rows = []
        self.description = None
        self.rowcount = -1
        self.fast_executemany = False  # aceito e ignorado

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self._rows = []

    def execute(self, sql, params=()):
        params = _params(params)
        self._rows, self.description, self.rowcount = [], None, -1
        try:
            fn = find_handler(sql)
            if fn:
                self._conn._attach_referenced(sql)
                self._apply_handler_result(fn(self._conn._sqlite, sql, params))
                return self
            try:
                tsql, tparams = translate(sql, params)
            except Untranslatable as e:
                raise DemoNotCovered(f"{e}. Query: {sql}") from e
            self._conn._attach_referenced(sql)
            cur = self._conn._sqlite.execute(tsql, tparams)
            self.description = cur.description
            self.rowcount = cur.rowcount
            self._rows = cur.fetchall() if cur.description else []
        except sqlite3.Error as e:
            raise DemoDatabaseError(str(e)) from e
        return self

    def executemany(self, sql, seq):
        total = 0
        for params in seq:
            self.execute(sql, params)
            total += max(self.rowcount, 0)
        self.rowcount = total
        return self

    def _apply_handler_result(self, result):
        if isinstance(result, int):
            self.rowcount = result
        elif result:
            keys = list(result[0])
            self.description = tuple((k, None, None, None, None, None, None) for k in keys)
            self._rows = [tuple(r[k] for k in keys) for r in result]
        else:
            self.description = ()

    def fetchall(self):
        rows, self._rows = self._rows, []
        return rows

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None

    def nextset(self):
        return False


class DemoConnection:
    """Abre `:memory:` como main e liga cada arquivo so quando uma query o cita.

    O proprio banco entra primeiro, entao nomes sem qualificador (`TB`) resolvem para
    ele e `DB.TB` aponta para o mesmo handle. Os schemas de 2 partes (`twilio.T`) que
    pertencem ao banco (`SCHEMAS_POR_BANCO`) sao ligados no connect; os demais bancos
    (3 partes `DB..T`) sob demanda, ja que o SQLite aceita no maximo 10 ATTACH por
    conexao e o projeto usa mais arquivos que isso. O SQLite nao liga bancos dentro de uma transacao aberta:
    citar um banco novo depois de uma escrita nao commitada gera erro claro.
    """

    def __init__(self, database: str):
        demo_dir().mkdir(parents=True, exist_ok=True)
        self.database = database
        self._sqlite = sqlite3.connect(":memory:", detect_types=0)  # transacao implicita
        self._attached = set()  # nomes em minusculas (o SQLite ignora maiusculas)
        self._attach([database])
        self._attach_schemas_do_banco(database)

    def _attach_schemas_do_banco(self, database):
        wanted = {k.lower(): v for k, v in SCHEMAS_POR_BANCO.items()}.get(database.lower(), ())
        files = _existing_files()
        self._attach([s for s in wanted if s.lower() in files])

    def _attach_referenced(self, sql):
        # So bancos de 3 partes (`DB..T`) sao ligados sob demanda; schemas de 2 partes
        # ja vieram no connect (ver __init__), entao alias igual a schema nao quebra.
        self._attach(sorted(set(referenced_databases(sql))))

    def _attach(self, databases):
        files = _existing_files()
        for name in databases:
            name = files.get(name.lower(), name)
            if name.lower() in self._attached:
                continue
            if self._sqlite.in_transaction:
                raise DemoDatabaseError(
                    f"Banco {name!r} citado so depois de iniciar a transacao: "
                    "o SQLite nao liga bancos dentro de uma transacao aberta"
                )
            path = _db_path(name).replace("'", "''")
            self._sqlite.execute(f"ATTACH DATABASE '{path}' AS {name}")
            self._attached.add(name.lower())

    def cursor(self):
        return DemoCursor(self)

    def commit(self):
        self._sqlite.commit()

    def rollback(self):
        self._sqlite.rollback()

    def close(self):
        self._sqlite.close()


def connect_demo(database: str) -> DemoConnection:
    return DemoConnection(database)
