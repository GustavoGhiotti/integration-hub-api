# KIT — copiar como está
"""Caixa de saida do modo demo: mensagens gravadas em disco em vez de enviadas."""
import itertools
import json
from datetime import datetime
from pathlib import Path

from .settings import demo_dir

_counter = itertools.count(1)


def write_outbox(channel: str, payload: dict) -> Path:
    folder = demo_dir() / "outbox" / channel
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    while True:
        path = folder / f"{stamp}-{next(_counter)}.json"
        try:
            with open(path, "x", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
            return path
        except FileExistsError:
            continue
