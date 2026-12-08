# KIT — copiar como está
"""Configuracao do modo demo (somente stdlib). O que e do projeto vem de `projeto.py`."""
import os
from pathlib import Path

from .projeto import ROTAS_SEM_DEMO


def project_root() -> Path:
    """Raiz do projeto: `DEMO_ROOT` (env) ou o 1o diretorio acima que tenha `run.py` ou `.demo-root`."""
    override = os.environ.get("DEMO_ROOT")
    if override:
        return Path(override)
    for pasta in Path(__file__).resolve().parents:
        if (pasta / "run.py").exists() or (pasta / ".demo-root").exists():
            return pasta
    raise RuntimeError("Raiz do projeto nao encontrada: crie `.demo-root` na raiz ou defina DEMO_ROOT")


def is_demo() -> bool:
    """True quando DEMO_MODE esta ligado (1/true/yes/on). Padrao: False."""
    return os.environ.get("DEMO_MODE", "").strip().lower() in ("1", "true", "yes", "on")


def bind_host() -> str:
    """Demo so escuta em loopback; producao segue em 0.0.0.0."""
    return "127.0.0.1" if is_demo() else "0.0.0.0"


def rota_sem_demo(path: str) -> bool:
    return any(path.startswith(prefixo) for prefixo in ROTAS_SEM_DEMO)


def demo_dir() -> Path:
    """Pasta dos bancos SQLite. `DEMO_DIR` sobrescreve (usado nos testes)."""
    override = os.environ.get("DEMO_DIR")
    return Path(override) if override else project_root() / "runtime" / "demo"
