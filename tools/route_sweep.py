"""Varredura de rotas no modo demo: chama toda rota registrada com entrada minima.

Uso (de integration-hub-api/): python tools/route_sweep.py
Lista as rotas que respondem 5xx diferente de 501 (501 = "indisponivel na demo").
Sai com 1 se houver alguma.
Verifica alcancabilidade (sem 5xx), nao comportamento; o comportamento esta em
tests/demo/test_fluxos_principais.py. Usa pasta demo temporaria; nao toca em runtime/.
"""
import base64
import os
import re
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

_tmp = tempfile.mkdtemp(prefix="route_sweep_")
os.environ["DEMO_DIR"] = _tmp

from src.infrastructure.demo.bootstrap import enable_demo  # noqa: E402

enable_demo(reset=True)

from app import create_app  # noqa: E402

PULAR = {"static"}


def _url(rule) -> str:
    def sub(m):
        conv = (m.group(1) or "string").split("(")[0]
        return "1" if conv in ("int", "float", "number") else "x"

    return re.sub(r"<(?:([^:>]+):)?[^>]+>", sub, rule.rule)


def main() -> int:
    app = create_app()
    app.config["PROPAGATE_EXCEPTIONS"] = False
    client = app.test_client()
    basic = base64.b64encode(b"operador.demo:demo123").decode()
    token = client.get("/auth/token", headers={"Authorization": f"Basic {basic}"}).get_json()["token"]
    headers = {"Authorization": f"Bearer {token}", "cpfCnpj": "00010433236"}

    problemas, total = [], 0
    for rule in sorted(app.url_map.iter_rules(), key=lambda r: r.rule):
        if rule.endpoint in PULAR:
            continue
        for metodo in sorted(rule.methods - {"HEAD", "OPTIONS"}):
            total += 1
            url = _url(rule)
            kw = {"headers": headers}
            if metodo in ("POST", "PUT", "PATCH"):
                kw["json"] = {}
            try:
                resp = client.open(url, method=metodo, **kw)
                status, corpo = resp.status_code, resp.get_data()[:140].decode("utf-8", "replace").replace("\n", " ")
            except Exception as exc:  # excecao vazando do app
                status, corpo = 500, f"{type(exc).__name__}: {exc}"[:140]
            if status >= 500 and status != 501:
                problemas.append((metodo, rule.rule, status, corpo))
    print(f"{total} chamadas, {len(problemas)} com 5xx (exceto 501)")
    for metodo, rota, status, corpo in problemas:
        print(f"  {status} {metodo} {rota} -> {corpo}")
    return 1 if problemas else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)  # threads de fundo (auditoria) nao devem segurar o processo
