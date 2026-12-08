# PROJETO — reescrever por projeto
"""Fakes das integracoes do hub no modo demo.

Importado por `enable_demo()` quando existe. Cada modulo registra, ao ser importado,
seus handlers de SQL (`@handler`) e seus fakes HTTP (`@fake_http`).
"""
import importlib

# Ordem importa nos handlers de trecho de SQL (o primeiro que casa vence).
_MODULOS = (
    "procedures", "sql_handlers", "collectsys_comum", "collectsys_acordos", "collectsys",
    "banco_beta", "messaging", "directory",
)


def carregar() -> None:
    for nome in _MODULOS:
        importlib.import_module(f"{__name__}.{nome}")


def recarregar() -> None:
    """Zera os registros e registra tudo de novo (usado nos testes, que limpam os registros)."""
    from ..handlers import clear_handlers
    from ..http_fakes import clear_fakes

    clear_handlers()
    clear_fakes()
    for nome in _MODULOS:
        modulo = importlib.import_module(f"{__name__}.{nome}")
        importlib.reload(modulo)


carregar()
