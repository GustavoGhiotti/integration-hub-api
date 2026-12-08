# KIT — copiar como está
"""Registro de handlers: respostas customizadas para queries que o tradutor nao cobre.

    @handler("sp_enviar_email")        # so um identificador = nome de procedure
    def _(conn, sql, params):          # conn: sqlite3.Connection
        return [{"id": 1}]             # list[dict] = result set; int = rowcount

    @handler("FROM TB_X WHERE")        # qualquer outro texto = trecho do SQL

- Handler de procedure so casa `EXEC [schema.]nome` pelo nome inteiro (sem
  diferenciar maiusculas, sem schema e colchetes).
- Handler de trecho so casa queries que nao sao EXEC, por substring.
"""
import re

_HANDLERS = []  # [(match_minusculo, fn)] em ordem de registro

_PROC_NAME = re.compile(r"^(?:\w+\.)?\w+$")
_LEADING = re.compile(r"^(?:\s+|--[^\n]*|/\*.*?\*/)*", re.DOTALL)
_EXEC = re.compile(r"EXEC(?:UTE)?\s+((?:\[[^\]]+\]|\w+)(?:\s*\.\s*(?:\[[^\]]+\]|\w+))*)", re.IGNORECASE)


def handler(match: str):
    def register(fn):
        _HANDLERS.append((match.strip().lower(), fn))
        return fn
    return register


def _procedure_name(sql: str):
    """Nome da procedure (minusculo, sem schema/colchetes) se o SQL comeca com EXEC."""
    m = _EXEC.match(sql, _LEADING.match(sql).end())
    if not m:
        return None
    return re.sub(r"[\[\]\s]", "", m.group(1)).split(".")[-1].lower()


def find_handler(sql: str):
    proc = _procedure_name(sql)
    low = sql.lower()
    for match, fn in _HANDLERS:
        is_proc = bool(_PROC_NAME.match(match))
        if proc is not None:
            if is_proc and match.split(".")[-1] == proc:
                return fn
        elif not is_proc and match in low:
            return fn
    return None


def clear_handlers() -> None:
    """Esvazia o registro (isolamento nos testes)."""
    _HANDLERS.clear()
