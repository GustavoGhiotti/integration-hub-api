# PROJETO — reescrever por projeto
"""Handlers das procedures (`EXEC [schema].[proc]`) que os fluxos do hub alcancam.

Hoje so a auditoria da API: o `SqlApiAuditRepository` grava por tres procedures
(`[API].[SP_API_*]`, e `[ApiHomolog]` em homologacao). No demo cada uma escreve nas
tabelas `LOGS_ROBOS.TB_API_EXECUCAO` / `TB_API_ETAPA` (colunas = parametros sem `@`).
Sem elas a thread de auditoria tenta de novo para sempre e imprime um traceback.
"""
import json
import re
import sqlite3
from datetime import date, datetime

from ..handlers import handler

_PARAMETRO = re.compile(r"@(\w+)\s*=\s*\?")


def _valor(v):
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (dict, list, tuple)):
        return json.dumps(v, ensure_ascii=False, default=str)
    return v


def _colunas_e_valores(sql: str, params: tuple) -> dict:
    nomes = _PARAMETRO.findall(sql)
    return {nome: _valor(valor) for nome, valor in zip(nomes, params)}


@handler("SP_API_EXECUCAO_INICIAR")
def _execucao_iniciar(conn: sqlite3.Connection, sql: str, params: tuple) -> int:
    dados = _colunas_e_valores(sql, params)
    colunas = ", ".join(dados)
    marcas = ", ".join("?" for _ in dados)
    conn.execute(f"INSERT OR REPLACE INTO TB_API_EXECUCAO ({colunas}) VALUES ({marcas})", tuple(dados.values()))
    return 1


@handler("SP_API_EXECUCAO_FINALIZAR")
def _execucao_finalizar(conn: sqlite3.Connection, sql: str, params: tuple) -> int:
    dados = _colunas_e_valores(sql, params)
    chave = dados.pop("ID_EXECUCAO")
    # Se o "iniciar" ainda nao chegou, cria a linha: a finalizacao nunca se perde.
    conn.execute("INSERT OR IGNORE INTO TB_API_EXECUCAO (ID_EXECUCAO) VALUES (?)", (chave,))
    sets = ", ".join(f"{c} = ?" for c in dados)
    cur = conn.execute(f"UPDATE TB_API_EXECUCAO SET {sets} WHERE ID_EXECUCAO = ?", (*dados.values(), chave))
    return cur.rowcount


@handler("SP_API_ETAPA_REGISTRAR")
def _etapa_registrar(conn: sqlite3.Connection, sql: str, params: tuple) -> int:
    dados = _colunas_e_valores(sql, params)
    colunas = ", ".join(dados)
    marcas = ", ".join("?" for _ in dados)
    conn.execute(f"INSERT INTO TB_API_ETAPA ({colunas}) VALUES ({marcas})", tuple(dados.values()))
    return 1
