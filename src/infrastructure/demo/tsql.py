# KIT — copiar como está
"""Tradutor T-SQL -> SQLite para o modo demo (somente stdlib).

`translate(sql, params)` reescreve o SQL e devolve `(sql, params)`; os parametros
so mudam de ordem no caso de `TOP (?)`, cujo valor vai para o fim (LIMIT ?).
`referenced_databases(sql)` lista os bancos citados em nomes de 3 partes.
O que nao tem traducao segura levanta `Untranslatable`.

Convencoes de nomes:
  - `DB..T`, `DB.dbo.T`, `DB.qualquer.T` viram `DB.T` (banco ATTACHed).
  - `dbo.T` vira `T`; outros schemas de 2 partes (`twilio.T`) ficam como estao.

Cada regra e uma funcao pequena, aplicada em ordem fixa por `translate`.
Literais de string sao mascarados antes das regras, entao nada dentro delas
e alterado nem contado como parametro `?`.
"""
import re

__all__ = ["Untranslatable", "translate", "referenced_databases", "referenced_schemas"]


class Untranslatable(Exception):
    """O SQL usa um recurso de T-SQL sem equivalente seguro em SQLite."""


# -------------------------------------------------------------- comentarios
_STRING_OR_COMMENT = re.compile(r"'(?:[^']|'')*'|--[^\n]*|/\*.*?\*/", re.DOTALL)


def _strip_comments(sql):
    """Remove `-- ...` e `/* ... */` fora de strings (mantem as quebras de linha)."""

    def repl(m):
        text = m.group(0)
        if text[0] == "'":
            return text
        return "\n" * text.count("\n") if text.startswith("/*") else ""

    return _STRING_OR_COMMENT.sub(repl, sql)


# ---------------------------------------------------------------- literais
_STRING = re.compile(r"(?<![A-Za-z0-9_])N?'(?:[^']|'')*'")
_MASK = re.compile(r"\x00(\d+)\x00")


def _mask_strings(sql):
    literals = []

    def keep(m):
        text = m.group(0)
        literals.append(text[1:] if text[0] == "N" else text)  # N'x' -> 'x'
        return f"\x00{len(literals) - 1}\x00"

    return _STRING.sub(keep, sql), literals


def _unmask_strings(sql, literals):
    return _MASK.sub(lambda m: literals[int(m.group(1))], sql)


# ---------------------------------------------------------- nao traduziveis
_UNTRANSLATABLE = [
    (r"\bMERGE\b", "MERGE"),
    (r"\bOUTPUT\s+(INSERTED|DELETED)\b", "OUTPUT INSERTED/DELETED"),
    (r"#\w", "tabela temporaria (#temp)"),
    (r"\b(CROSS|OUTER)\s+APPLY\b", "CROSS/OUTER APPLY"),
    (r"\bEXEC(UTE)?\b", "EXEC"),
]


def _check_untranslatable(sql):
    for pattern, name in _UNTRANSLATABLE:
        if re.search(pattern, sql, re.IGNORECASE):
            raise Untranslatable(f"{name} nao e suportado no modo demo")


# ------------------------------------------------------------------ nomes
# Colunas do T-SQL que sao palavras reservadas no SQLite: continuam entre aspas ([TO] -> "TO").
_RESERVADAS = {"TO", "ORDER", "GROUP", "INDEX", "KEY", "DEFAULT", "CHECK", "TABLE", "VALUES", "DESC", "ASC"}


def _brackets(sql):
    """[nome] -> nome; [Nome Com Espaco] -> "Nome Com Espaco"; [TO] -> "TO"."""

    def repl(m):
        name = m.group(1)
        if re.fullmatch(r"\w+", name) and name.upper() not in _RESERVADAS:
            return name
        return f'"{name}"'

    return re.sub(r"\[([^\]]+)\]", repl, sql)


_THREE_PART = re.compile(r"\b(\w+)\.(\w*)\.(\w+)\b")


def _three_part_names(sql):
    return _THREE_PART.sub(r"\1.\3", sql)


def _drop_dbo(sql):
    return re.sub(r"\bdbo\.(?=\w)", "", sql, flags=re.IGNORECASE)


def _drop_nolock(sql):
    return re.sub(r"\s+WITH\s*\(\s*NOLOCK\s*\)", "", sql, flags=re.IGNORECASE)


# ------------------------------------------------------- funcoes simples
def _now(sql):
    sql = re.sub(
        r"\bCAST\s*\(\s*(?:GETDATE|SYSDATETIME)\s*\(\s*\)\s+AS\s+DATE\s*\)",
        "date('now','localtime')",
        sql,
        flags=re.IGNORECASE,
    )
    sql = re.sub(r"\bSYSUTCDATETIME\s*\(\s*\)", "datetime('now')", sql, flags=re.IGNORECASE)
    return re.sub(
        r"\b(?:GETDATE|SYSDATETIME)\s*\(\s*\)", "datetime('now','localtime')", sql, flags=re.IGNORECASE
    )


def _collate(sql):
    """COLLATE do SQL Server: BIN/CS = comparacao binaria (padrao do SQLite) -> some; CI -> NOCASE."""

    def repl(m):
        nome = m.group(1).upper()
        if "BIN" in nome or "_CS_" in nome:
            return ""
        if "_CI_" in nome:
            return " COLLATE NOCASE"
        raise Untranslatable(f"COLLATE {m.group(1)} nao e suportado no modo demo")

    return re.sub(r"\s+COLLATE\s+(\w+)", repl, sql, flags=re.IGNORECASE)


def _delete_sem_from(sql):
    """`DELETE tabela WHERE ...` (T-SQL) -> `DELETE FROM tabela WHERE ...`."""
    return re.sub(r'\bDELETE\s+(?!FROM\b)(?=[\w"])', "DELETE FROM ", sql, flags=re.IGNORECASE)


def _renames(sql):
    sql = re.sub(r"\bISNULL\s*\(", "IFNULL(", sql, flags=re.IGNORECASE)
    return re.sub(r"\bLEN\s*\(", "LENGTH(", sql, flags=re.IGNORECASE)


# ------------------------------------------- funcoes com argumentos (DATEADD...)
def _find_call(sql, name, pos=0):
    """Acha a 1a chamada `name(...)`; devolve (inicio, fim, [args]) ou None."""
    m = re.compile(rf"\b{name}\s*\(", re.IGNORECASE).search(sql, pos)
    if not m:
        return None
    depth, args, start = 1, [], m.end()
    for i in range(m.end(), len(sql)):
        c = sql[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                args.append(sql[start:i].strip())
                return m.start(), i + 1, args
        elif c == "," and depth == 1:
            args.append(sql[start:i].strip())
            start = i + 1
    raise Untranslatable(f"parenteses desbalanceados em {name}(...)")


def _rewrite_calls(sql, name, builder):
    # Reescreve a mais externa primeiro; o resultado ainda contem as internas,
    # que sao pegas nas voltas seguintes.
    # Se o builder devolver None, a chamada fica como esta e a busca segue adiante.
    pos = 0
    while (call := _find_call(sql, name, pos)) is not None:
        start, end, args = call
        new = builder(args)
        if new is None:
            pos = start + 1
        else:
            sql = sql[:start] + new + sql[end:]
    return sql


_DATEADD_UNITS = {
    "DAY": "days", "MONTH": "months", "YEAR": "years",
    "HOUR": "hours", "MINUTE": "minutes", "SECOND": "seconds",
}


def _dateadd(args):
    if len(args) != 3:
        raise Untranslatable("DATEADD com argumentos inesperados")
    unit, amount, expr = args
    if unit.upper() not in _DATEADD_UNITS or not re.fullmatch(r"[+-]?\d+", amount):
        raise Untranslatable(f"DATEADD({unit}, {amount}, ...) nao suportado")
    modifier = f"'{int(amount):+d} {_DATEADD_UNITS[unit.upper()]}'"
    if re.fullmatch(r"(?:GETDATE|SYSDATETIME)\s*\(\s*\)", expr, re.IGNORECASE):
        return f"datetime('now','localtime',{modifier})"
    return f"datetime({expr}, {modifier})"


def _datediff(args):
    if len(args) != 3 or args[0].upper() != "DAY":
        raise Untranslatable("so DATEDIFF(DAY, a, b) e suportado")
    # Fronteiras de dia como no T-SQL (date()), mantendo a ordem dos operandos
    # (os `?` ligam na mesma posicao): DATEDIFF(DAY, a, b) = b - a.
    return f"CAST(-(julianday(date({args[1]})) - julianday(date({args[2]}))) AS INTEGER)"


_CONVERT_DATE_STYLES = {"103": "%d/%m/%Y", "23": "%Y-%m-%d", "120": "%Y-%m-%d %H:%M:%S"}
_TEXT_TYPES = ("VARCHAR", "NVARCHAR", "CHAR")
_CAST_TYPES = {"VARCHAR": "TEXT", "NVARCHAR": "TEXT", "CHAR": "TEXT", "INT": "INTEGER", "BIGINT": "INTEGER"}


def _convert(args):
    if len(args) not in (2, 3):
        raise Untranslatable("CONVERT com argumentos inesperados")
    base_type = re.sub(r"\s*\(.*\)$", "", args[0]).upper()
    if len(args) == 3:
        fmt = _CONVERT_DATE_STYLES.get(args[2])
        if base_type not in _TEXT_TYPES or fmt is None:
            raise Untranslatable(f"CONVERT({args[0]}, ..., {args[2]}) nao suportado")
        return f"strftime('{fmt}', {args[1]})"
    if base_type not in _CAST_TYPES:
        raise Untranslatable(f"CONVERT para {args[0]} nao suportado")
    return f"CAST({args[1]} AS {_CAST_TYPES[base_type]})"


_DATETIME_CASTS = ("DATETIME", "DATETIME2", "SMALLDATETIME")


def _cast_dates(args):
    """CAST(x AS DATE) -> date(x); CAST(x AS DATETIME...) -> datetime(x)."""
    m = re.fullmatch(r"(.*?)\s+AS\s+(\w+)\s*(?:\(.*\))?", args[0], re.IGNORECASE | re.DOTALL)
    if not m:
        return None
    expr, type_name = m.group(1), m.group(2).upper()
    if type_name == "DATE":
        return f"date({expr})"
    if type_name in _DATETIME_CASTS:
        return f"datetime({expr})"
    if type_name in ("TIME", "DATETIMEOFFSET"):
        raise Untranslatable(f"CAST para {type_name} nao suportado")
    return None


# -------------------------------------------------------------------- TOP
_TOP = re.compile(
    r"\bSELECT\s+(DISTINCT\s+)?TOP\s+(\(\s*\?\s*\)|\?|\(\s*\d+\s*\)|\d+)\s+", re.IGNORECASE
)


def _top(sql, params):
    """`SELECT TOP n ...` -> `SELECT ... LIMIT n` (so no SELECT principal)."""
    matches = list(_TOP.finditer(sql))
    if not matches:
        if re.search(r"\bTOP\b", sql, re.IGNORECASE):
            raise Untranslatable("forma de TOP nao suportada")
        return sql, params
    m = matches[0]
    if len(matches) > 1 or sql[: m.start()].strip() or re.search(r"\bUNION\b", sql, re.IGNORECASE):
        raise Untranslatable("TOP so e suportado no SELECT principal, sem UNION")
    limit = m.group(2).strip("() \t\r\n")
    if limit == "?":
        # O TOP vem antes de qualquer outro `?`, entao seu valor e o 1o parametro.
        params = params[1:] + params[:1]
    sql = "SELECT " + (m.group(1) or "") + sql[m.end():]
    return sql.rstrip().rstrip(";").rstrip() + f" LIMIT {limit}", params


# ---------------------------------------------------------------- publico
def translate(sql, params=()):
    """Traduz `sql` de T-SQL para SQLite. Devolve `(sql, params)`."""
    params = tuple(params)
    sql, literals = _mask_strings(_strip_comments(sql))
    _check_untranslatable(sql)
    sql = _brackets(sql)
    sql = _drop_nolock(sql)
    sql = _three_part_names(sql)
    sql = _drop_dbo(sql)
    sql = _rewrite_calls(sql, "DATEADD", _dateadd)
    sql = _rewrite_calls(sql, "DATEDIFF", _datediff)
    sql = _rewrite_calls(sql, "CONVERT", _convert)
    sql = _now(sql)
    sql = _collate(sql)
    sql = _delete_sem_from(sql)
    sql = _rewrite_calls(sql, "CAST", _cast_dates)
    sql = _renames(sql)
    sql, params = _top(sql, params)
    return _unmask_strings(sql, literals), params


def referenced_databases(sql):
    """Bancos citados em nomes de 3 partes (`DB..T`, `DB.dbo.T`, `[DB].[s].[T]`)."""
    masked, _ = _mask_strings(_strip_comments(sql))
    found = {m.group(1) for m in _THREE_PART.finditer(_brackets(masked))}
    return {name for name in found if name.lower() != "dbo"}


_TWO_PART = re.compile(r"\b([A-Za-z_]\w*)\.(?=\w)")


def referenced_schemas(sql):
    """Primeiro nome de qualquer `X.Y` (`schema.T`, `[schema].[T]`, `DB.dbo.T`), exceto `dbo`.

    So candidatos: quem chama confere se existe um arquivo com esse nome (aliases como
    `t.COL` aparecem aqui, mas nao tem arquivo e sao ignorados).
    """
    masked, _ = _mask_strings(_strip_comments(sql))
    return {m.group(1) for m in _TWO_PART.finditer(_brackets(masked)) if m.group(1).lower() != "dbo"}
