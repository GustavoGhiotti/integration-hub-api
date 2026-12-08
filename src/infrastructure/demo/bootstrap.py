# KIT — copiar como está
"""Liga o modo demo. Deve rodar ANTES de importar `app`/`env_load` (leem o ambiente)."""
import importlib.util
import os
import secrets

from . import network_guard
from .network_guard import install_network_guard
from .http_fakes import install_http_fakes
from .projeto import (CONFIG, DESLIGAR, FIXOS, IDS_ALEATORIOS, PACOTE_FAKES, SEGREDOS,
                      SEGREDOS_LONGOS, SERVIDORES, URLS)
from .seed import ensure_seeded

BANNER = "MODO DEMO — dados fictícios, nada é enviado para fora"


def _preencher_env() -> None:
    def default(nome, valor):
        if not (os.environ.get(nome) or "").strip():
            os.environ[nome] = valor

    for nome, valor in FIXOS.items():
        default(nome, valor)
    for nome in SERVIDORES:
        default(nome, "servidor-demo.exemplo.invalid")
    for nome, host in URLS.items():
        default(nome, f"https://{host}.exemplo.invalid")
    for nome in SEGREDOS_LONGOS:  # aleatorios por execucao
        default(nome, secrets.token_urlsafe(32))
    for nome in SEGREDOS:
        default(nome, secrets.token_urlsafe(16))
    for nome, valor in CONFIG.items():
        default(nome, valor)
    for nome, (prefixo, n) in IDS_ALEATORIOS.items():
        default(nome, prefixo + secrets.token_hex(n))


def enable_demo(reset: bool = False) -> None:
    """Idempotente: se a guarda de rede ja esta instalada, a chamada nao faz nada."""
    if network_guard._patched:
        return
    os.environ["DEMO_MODE"] = "true"
    # Nada de processos auxiliares na demo (lista em projeto.DESLIGAR).
    for nome in DESLIGAR:
        os.environ[nome] = "false"
    _preencher_env()
    print(BANNER, flush=True)
    ensure_seeded(reset)
    install_network_guard()
    install_http_fakes()
    if importlib.util.find_spec(PACOTE_FAKES) is not None:
        importlib.import_module(PACOTE_FAKES)
