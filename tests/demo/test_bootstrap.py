"""enable_demo liga tudo; create_app sobe sem .env; DemoNotCovered vira 501."""
import os
import sys
from unittest import mock

import pytest

from src.infrastructure.demo.errors import DemoNotCovered
from src.infrastructure.demo.handlers import clear_handlers
from src.infrastructure.demo.http_fakes import uninstall_http_fakes
from src.infrastructure.demo.network_guard import uninstall_network_guard
from src.infrastructure.demo.settings import is_demo

BANNER = "MODO DEMO — dados fictícios, nada é enviado para fora"


@pytest.fixture(autouse=True)
def isolado(tmp_path):
    """Ambiente, guarda de rede e fakes HTTP voltam ao que eram depois de cada teste."""
    antes = dict(os.environ)
    os.environ["DEMO_DIR"] = str(tmp_path)
    for nome in ("DEMO_MODE", "DB_USER", "DB_PASSWORD", "JWT_SECRET", "BOT_AUTOSTART", "ENABLE_TELEGRAM_BOT"):
        os.environ.pop(nome, None)
    clear_handlers()
    yield tmp_path
    uninstall_http_fakes()
    uninstall_network_guard()
    clear_handlers()
    os.environ.clear()
    os.environ.update(antes)


def test_banner_impresso(capsys):
    from src.infrastructure.demo.bootstrap import enable_demo

    enable_demo()
    assert BANNER in capsys.readouterr().out


def test_enable_demo_preenche_env_sem_sobrescrever_e_desliga_bot():
    from src.infrastructure.demo.bootstrap import enable_demo

    os.environ["DB_USER"] = "do_usuario"
    os.environ["BOT_AUTOSTART"] = "true"
    enable_demo()
    assert is_demo()
    assert os.environ["DB_USER"] == "do_usuario"
    assert os.environ["DB_PASSWORD"] == "demo"
    assert os.environ["JWT_SECRET"]
    assert os.environ["INFOBIP_BASE_URL"].endswith(".exemplo.invalid")
    assert os.environ["BOT_AUTOSTART"] == "false" and os.environ["ENABLE_TELEGRAM_BOT"] == "false"


def test_jwt_secret_muda_a_cada_execucao():
    from src.infrastructure.demo.bootstrap import enable_demo

    enable_demo()
    primeiro = os.environ.pop("JWT_SECRET")
    uninstall_network_guard()  # sem isso a segunda chamada e no-op (idempotente)
    enable_demo()
    assert os.environ["JWT_SECRET"] != primeiro


def test_create_app_em_demo_sem_env():
    from src.infrastructure.demo.bootstrap import enable_demo

    enable_demo()
    from app import create_app

    assert create_app() is not None


def test_rota_nao_coberta_retorna_501():
    from src.infrastructure.demo.bootstrap import enable_demo

    enable_demo()
    from app import create_app

    app = create_app()

    @app.route("/_teste/nao-coberta")
    def _nao_coberta():
        raise DemoNotCovered("SELECT algo que nao existe")

    resp = app.test_client().get("/_teste/nao-coberta")
    assert resp.status_code == 501
    assert resp.get_json() == {"erro": "indisponível na demo"}


def test_producao_nao_vira_demo_e_tenta_pyodbc():
    assert not is_demo()
    os.environ["DB_USER"], os.environ["DB_PASSWORD"] = "u", "p"
    from src.infrastructure.database import sql_server_connection as mod

    falso = mock.MagicMock()
    with mock.patch.object(mod, "pyodbc", falso):
        mod.SQLServerConnection("DB_66", "DB_EMAIL")._connect()
    falso.connect.assert_called_once()
    assert "DATABASE=DB_EMAIL" in falso.connect.call_args.args[0]


def test_demo_conecta_no_sqlite_e_nao_no_pyodbc():
    from src.infrastructure.demo.bootstrap import enable_demo

    enable_demo()
    from src.infrastructure.database import sql_server_connection as mod
    from src.infrastructure.demo.sqlite_backend import DemoConnection

    with mock.patch.object(mod, "pyodbc", None):
        con = mod.SQLServerConnection("DB_66", "DB_EMAIL")._connect()
    assert isinstance(con, DemoConnection)


# ------------------------------------------------ DEMO_MODE so no ambiente
def _guarda_ligada():
    from src.infrastructure.demo import network_guard

    return bool(network_guard._patched)


def test_demo_mode_no_ambiente_liga_tudo_no_create_app(capsys):
    os.environ["DEMO_MODE"] = "true"
    from app import create_app
    from src.infrastructure.demo.seed import _semeado

    create_app()
    assert _guarda_ligada()
    assert _semeado()
    assert capsys.readouterr().out.count(BANNER) == 1
    create_app()  # segunda chamada nao repete o banner
    assert BANNER not in capsys.readouterr().out


def test_enable_demo_duas_vezes_imprime_banner_uma_vez(capsys):
    from src.infrastructure.demo.bootstrap import enable_demo

    enable_demo()
    enable_demo(reset=True)
    assert capsys.readouterr().out.count(BANNER) == 1


def test_host_so_loopback_quando_demo_por_ambiente():
    from src.infrastructure.demo.settings import bind_host

    assert bind_host() == "0.0.0.0"
    os.environ["DEMO_MODE"] = "true"
    assert bind_host() == "127.0.0.1"


def test_producao_nao_instala_guarda():
    from app import create_app

    create_app()
    assert not _guarda_ligada()
