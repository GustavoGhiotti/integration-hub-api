"""Lista, por banco, as tabelas e colunas citadas nas queries dos repositorios do hub.

Insumo para escrever `src/infrastructure/demo/schema/<BANCO>.sql`.

Uso (a partir de integration-hub-api/):
    python tools/list_tables.py            # texto
    python tools/list_tables.py --json     # JSON

Heuristica (regex, nao um parser de T-SQL): para cada classe de
`src/infrastructure/repositories` descobre o banco de `SQLServerConnection(..., database="X")`,
acha as tabelas apos FROM/JOIN/INTO/UPDATE/DELETE/MERGE e junta as colunas citadas nas
queries com uma unica tabela (lista do INSERT, SET, SELECT, WHERE, ORDER BY).
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
REPOS = RAIZ / "src" / "infrastructure" / "repositories"

RE_CLASSE = re.compile(r"^class\s+(\w+)", re.M)
RE_BANCO = re.compile(r"""SQLServerConnection\([^)]*?database\s*=\s*["'](\w+)["']""", re.S)
RE_TABELA = re.compile(
    r"\b(?:FROM|JOIN|INTO|UPDATE|DELETE|MERGE)\s+((?:\[?\w+\]?\.){0,2}\[?\w+\]?)", re.I
)
RE_INSERT = re.compile(r"INSERT\s+INTO\s+[\w.\[\]]+\s*\(([^)]*)\)", re.I | re.S)
RE_SET = re.compile(r"\bSET\s+(.*?)(?:\bWHERE\b|\bOUTPUT\b|$)", re.I | re.S)
RE_ATRIBUICAO = re.compile(r"\b([A-Z][A-Z0-9_]{2,})\s*=", re.I)
RE_IDENT = re.compile(r"\b[A-Z][A-Z0-9_]{2,}\b")

# palavras T-SQL/funcoes que parecem colunas (tudo em maiusculas)
IGNORAR = {
    "SELECT", "FROM", "WHERE", "AND", "OR", "NOT", "NULL", "ORDER", "GROUP", "HAVING", "TOP",
    "INSERT", "INTO", "VALUES", "UPDATE", "SET", "DELETE", "JOIN", "INNER", "LEFT", "RIGHT",
    "OUTER", "CROSS", "APPLY", "ON", "AS", "IN", "IS", "LIKE", "EXISTS", "DISTINCT", "CASE",
    "WHEN", "THEN", "ELSE", "END", "WITH", "NOLOCK", "READPAST", "UPDLOCK", "ROWLOCK", "ASC",
    "DESC", "MERGE", "USING", "MATCHED", "OUTPUT", "INSERTED", "DELETED", "UNION", "ALL", "CAST",
    "CONVERT", "COUNT", "MAX", "MIN", "SUM", "ISNULL", "COALESCE", "UPPER", "LOWER", "LTRIM",
    "RTRIM", "GETDATE", "SYSUTCDATETIME", "DATEADD", "DATEDIFF", "DATE", "VARCHAR", "NVARCHAR",
    "INT", "BIGINT", "DECRYPTBYKEY", "OPEN", "CLOSE", "SYMMETRIC", "KEY", "DECRYPTION", "BY",
    "CERTIFICATE", "PASSWORD", "EXEC", "COLLATE", "MINUTE", "DAY", "BIN2", "OBJECT_ID", "TEMPDB",
    "TABLE", "CREATE", "DROP", "IF", "OVER", "PARTITION", "ROW_NUMBER", "MESSAGE_ID_LIKE",
}


def _sqls(trecho: str):
    """Strings entre aspas triplas ou simples que parecem SQL."""
    for m in re.finditer(r'(?:"""(.*?)"""|\'\'\'(.*?)\'\'\')', trecho, re.S):
        texto = m.group(1) or m.group(2)
        if re.search(r"\b(SELECT|INSERT|UPDATE|DELETE|MERGE)\b", texto, re.I):
            yield texto
    for m in re.finditer(r'(?<!")"((?:SELECT|INSERT|UPDATE|DELETE)[^"\n]*)"(?!")', trecho, re.I):
        yield m.group(1)


def _nome_tabela(bruto: str) -> str:
    partes = [p.strip("[]") for p in bruto.split(".")]
    if partes[-1].upper() in IGNORAR or partes[-1].startswith("#"):
        return ""
    if len(partes) == 3:  # [DB].schema.T
        partes = partes[1:]
    if len(partes) == 2 and partes[0].lower() == "dbo":
        partes = partes[1:]
    return ".".join(partes)


def _colunas(sql: str, tabelas: set) -> set:
    colunas = set()
    for m in RE_INSERT.finditer(sql):
        colunas.update(c.strip(" []\n\t").upper() for c in m.group(1).split(",") if c.strip())
    for m in RE_SET.finditer(sql):
        colunas.update(c.upper() for c in RE_ATRIBUICAO.findall(m.group(1)))
    nomes_tabela = {t.split(".")[-1].upper() for t in tabelas}
    nomes_tabela |= {p.upper() for t in tabelas for p in t.split(".")[:-1]}  # schemas
    sem_literais = re.sub(r"'[^']*'", "", sql)
    for ident in RE_IDENT.findall(sem_literais):
        up = ident.upper()
        if up not in IGNORAR and up not in nomes_tabela and not up.startswith(("TB_", "FN_", "SP_", "CERT_", "KEY_")):
            colunas.add(up)
    return colunas


def listar(repos: Path = REPOS) -> dict:
    """{banco: {tabela: set(colunas)}} dos repositorios em `repos`."""
    resultado = defaultdict(lambda: defaultdict(set))
    for arquivo in sorted(repos.glob("*.py")):
        texto = arquivo.read_text(encoding="utf-8-sig")
        classes = list(RE_CLASSE.finditer(texto))
        for i, cls in enumerate(classes):
            fim = classes[i + 1].start() if i + 1 < len(classes) else len(texto)
            trecho = texto[cls.start():fim]
            banco = RE_BANCO.search(trecho)
            if not banco:
                continue
            for sql in _sqls(trecho):
                tabelas = {t for t in (_nome_tabela(m) for m in RE_TABELA.findall(sql)) if t}
                if not tabelas:
                    continue
                for tabela in tabelas:
                    resultado[banco.group(1)][tabela]
                if len(tabelas) == 1:
                    resultado[banco.group(1)][next(iter(tabelas))] |= _colunas(sql, tabelas)
    return {
        b: {t: sorted(c for c in cols if c.isidentifier()) for t, cols in sorted(ts.items()) if t.upper() != "CTE"}
        for b, ts in sorted(resultado.items())
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true", help="saida em JSON")
    args = ap.parse_args(argv)
    dados = listar()
    if args.json:
        print(json.dumps(dados, ensure_ascii=False, indent=2))
        return 0
    for banco, tabelas in dados.items():
        print(f"[{banco}]")
        for tabela, colunas in tabelas.items():
            print(f"  {tabela}")
            if colunas:
                print(f"      {', '.join(colunas)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
