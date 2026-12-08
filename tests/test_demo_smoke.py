"""Smoke: sobe `python run.py --demo --reset-demo` de verdade e chama a API por HTTP."""
import base64
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_smoke(tmp_path):
    porta = _porta_livre()
    base = f"http://127.0.0.1:{porta}"
    env = {**os.environ, "DEMO_DIR": str(tmp_path / "demo"), "PYTHONUNBUFFERED": "1"}
    proc = subprocess.Popen(
        [sys.executable, "run.py", "--demo", "--reset-demo", "--port", str(porta)],
        cwd=RAIZ, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        limite = time.time() + 90
        status = None
        while time.time() < limite:
            if proc.poll() is not None:
                break
            try:
                status, _ = _get(f"{base}/sms/health")
            except OSError:
                status = None
            if status == 200:
                break
            time.sleep(0.5)
        assert status == 200, f"/sms/health nao respondeu 200 (status={status}, rc={proc.poll()})"

        basic = base64.b64encode(b"operador.demo:demo123").decode()
        status, corpo = _get(f"{base}/auth/token", {"Authorization": f"Basic {basic}"})
        assert status == 200, corpo
        token = json.loads(corpo)["token"]

        status, corpo = _get(
            f"{base}/acme/obter-dividas-ativa",
            {"Authorization": f"Bearer {token}", "cpfCnpj": "00010433236"},
        )
        assert status == 200, corpo
        assert json.loads(corpo)["possuiDividaAtiva"] is True
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
