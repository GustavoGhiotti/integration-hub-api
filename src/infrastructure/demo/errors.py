# KIT — copiar como está
"""Erros do modo demo."""
try:
    from pyodbc import Error as _BaseError
except ImportError:  # pyodbc ausente: o modulo continua importavel
    class _BaseError(Exception):
        pass


class DemoDatabaseError(_BaseError):
    """Erro de banco no modo demo; capturavel por `except pyodbc.Error`."""


class DemoNotCovered(Exception):
    """A query nao tem handler nem traducao no modo demo."""


class DemoNetworkBlocked(Exception):
    """Tentativa de conexao de rede para fora da maquina no modo demo."""
