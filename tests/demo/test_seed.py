import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

from src.domain.entities.documento import ValidacaoDocumento
from src.infrastructure.demo.handlers import clear_handlers, handler
from src.infrastructure.demo.seed import SENHA_DEMO, USUARIO_DEMO, ensure_seeded
from src.infrastructure.demo.settings import demo_dir
from src.infrastructure.demo.sqlite_backend import connect_demo

ALLOWLIST = Path(__file__).resolve().parents[2] / ".demo-allowlist"


@pytest.fixture(autouse=True)
def demo_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_DIR", str(tmp_path))
    clear_handlers()
    yield tmp_path
    clear_handlers()


def q(db, sql, params=()):
    con = sqlite3.connect(demo_dir() / f"{db}.sqlite3")
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def contagens():
    out = {}
    for arq in sorted(demo_dir().glob("*.sqlite3")):
        con = sqlite3.connect(arq)
        for (tabela,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            out[(arq.stem, tabela)] = con.execute(f'SELECT COUNT(*) FROM "{tabela}"').fetchone()[0]
        con.close()
    return out


def test_seed_idempotente():
    ensure_seeded()
    antes = contagens()
    ensure_seeded()
    assert contagens() == antes
    assert antes[("DB_DESENVOLVIMENTO", "__demo_meta")] >= 1


def test_reset_recria():
    ensure_seeded()
    esperado = contagens()
    con = sqlite3.connect(demo_dir() / "collectsys.sqlite3")
    con.execute("DELETE FROM DEMO_CLIENTES")
    con.commit()
    con.close()
    ensure_seeded()  # marcador presente: nao semeia de novo
    assert q("collectsys", "SELECT COUNT(*) FROM DEMO_CLIENTES") == [(0,)]
    ensure_seeded(reset=True)
    assert contagens() == esperado


def test_volumes_e_credores():
    ensure_seeded()
    assert q("collectsys", "SELECT COUNT(*) FROM DEMO_CLIENTES") == [(30,)]
    assert 60 <= q("collectsys", "SELECT COUNT(*) FROM DEMO_CONTRATOS")[0][0] <= 70
    nomes = {r[0] for r in q("collectsys", "SELECT NOME FROM DEMO_CREDORES")}
    assert nomes == {"Banco Alfa", "Banco Beta", "Banco Gama", "Banco Delta", "Banco Zeta", "Banco Eta"}
    usados = {r[0] for r in q("collectsys", "SELECT DISTINCT ID_CEDENTE FROM DEMO_CONTRATOS")}
    assert len(usados) == 6 and 3 in usados  # 3 = credor do PIX
    for db, tabela in [
        ("whatsapp", "TB_WHATSAPP_TEMPLATES"), ("whatsapp", "TB_WHATSAPP_TEMPLATE_EVENTOS"),
        ("twilio", "TB_TEMPLATES"), ("twilio", "TB_NUMEROS"), ("infobip", "TB_TEMPLATES"),
        ("infobip", "TB_NUMEROS"), ("infobip", "TB_WEBHOOK"), ("sinch", "TB_REGISTRO_SMS"),
        ("DB_PORTALACORDO", "TB_CHAT_MENSAGENS"), ("DB_CHATBOT", "TB_MENSAGENS"),
        ("DB_CHATBOT", "TB_MENSAGENS_VEGA"), ("DB_EMAIL", "MONITOR_SENDGRID_EVENTOS"),
        ("DB_EMAIL", "MONITOR_SENDGRID"), ("LOGS_ROBOS", "TB_API_EXECUCAO"),
        ("easycollector", "TB_CLIENTE_EMAIL"), ("msg", "TB_CARTEIRA"), ("DB_API", "TB_TOKEN_USUARIO"),
    ]:
        assert contagens()[(db, tabela)] > 0, (db, tabela)


def test_cpfs_validos_e_ficticios():
    ensure_seeded()
    cpfs = [r[0] for r in q("collectsys", "SELECT CPF FROM DEMO_CLIENTES")]
    assert len(set(cpfs)) == 30
    permitidos = set(ALLOWLIST.read_text(encoding="utf-8").split())
    for cpf in cpfs:
        assert re.fullmatch(r"\d{11}", cpf)
        assert ValidacaoDocumento(cpf).validar_documento(), cpf
        assert cpf.startswith("000")  # fictícios, gerados aleatoriamente; podem coincidir com um número real
        assert cpf not in permitidos


def test_telefones_e_emails_ficticios():
    ensure_seeded()
    for tel, email in q("collectsys", "SELECT TELEFONE, EMAIL FROM DEMO_CLIENTES"):
        assert re.fullmatch(r"119000\d{5}", tel)
        assert email.endswith("@empresa.example")
    emails = {r[0] for r in q("easycollector", "SELECT NM_EMAIL FROM TB_CLIENTE_EMAIL")}
    assert emails and all(e.endswith("@empresa.example") for e in emails)


def test_datas_relativas_a_hoje():
    ensure_seeded()
    hoje = date.today()
    venc = [date.fromisoformat(r[0][:10]) for r in q("collectsys", "SELECT DT_VENCIMENTO FROM DEMO_CONTRATOS")]
    assert min(venc) >= hoje - timedelta(days=90) and max(venc) <= hoje + timedelta(days=30)
    assert min(venc) < hoje < max(venc)
    for (dias,), (venc_s,) in zip(
        q("collectsys", "SELECT DIAS_ATRASO FROM DEMO_CONTRATOS ORDER BY ID_CONTRATO"),
        q("collectsys", "SELECT DT_VENCIMENTO FROM DEMO_CONTRATOS ORDER BY ID_CONTRATO"),
    ):
        assert dias == max(0, (hoje - date.fromisoformat(venc_s[:10])).days)
    recentes = q("DB_CHATBOT", "SELECT MAX(DATA_ENVIO) FROM TB_MENSAGENS")[0][0][:10]
    assert hoje - timedelta(days=10) <= date.fromisoformat(recentes) <= hoje


def test_seed_deterministico():
    ensure_seeded()
    a = q("collectsys", "SELECT * FROM DEMO_CLIENTES ORDER BY ID_CLIENTE")
    ensure_seeded(reset=True)
    assert q("collectsys", "SELECT * FROM DEMO_CLIENTES ORDER BY ID_CLIENTE") == a


# ---------------------------------------------------------------------------
# Queries reais dos repositorios do hub rodando sobre o seed via connect_demo
# ---------------------------------------------------------------------------
@pytest.fixture
def hub(monkeypatch):
    """Faz o SQLServerConnection do hub abrir connect_demo(<banco>) em vez de pyodbc."""
    for nome, valor in (("DB_USER", "u"), ("DB_PASSWORD", "p")):
        monkeypatch.setenv(nome, valor)
    from src.infrastructure.database.sql_server_connection import SQLServerConnection

    monkeypatch.setattr(
        SQLServerConnection, "_connect", lambda self: connect_demo(self._SQLServerConnection__banco)
    )
    ensure_seeded()


@pytest.fixture
def modelos_base(monkeypatch):
    """O repositorio publicado nao traz src/domain/models/base_request.py (cortado na
    anonimizacao) e o __init__ de src.application.services o importa; stub so se faltar."""
    import importlib
    import sys
    import types

    try:
        importlib.import_module("src.domain.models.base_request")
    except ModuleNotFoundError:
        pacote, modulo = types.ModuleType("src.domain.models"), types.ModuleType("src.domain.models.base_request")
        modulo.BaseRequest = type("BaseRequest", (), {})
        monkeypatch.setitem(sys.modules, "src.domain.models", pacote)
        monkeypatch.setitem(sys.modules, "src.domain.models.base_request", modulo)


def test_usuario_demo_autentica_com_authservice(hub, modelos_base):
    """A query real do UserAPI (APIAcme.TB_USUARIO, em T-SQL com chave simetrica) so precisa de
    um handler que entregue as colunas; o formato do seed e o que o AuthService valida."""
    import base64

    from flask import Flask
    from flask_jwt_extended import JWTManager, decode_token

    from src.application.services.auth_service import AuthService

    @handler("from [apiacme].[tb_usuario]")
    def _(conn, sql, params):
        cur = conn.execute(
            "SELECT ID, USERNAME, PASSWORD, ROTAS_PERMITIDAS, PROVEDOR, ATIVO, ID_USUARIO_COLLECTSYS, DT_REGISTRO "
            "FROM APIAcme.TB_USUARIO WHERE USERNAME = ? AND PASSWORD = ?",
            params,
        )
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    app = Flask(__name__)
    app.config["JWT_SECRET_KEY"] = "x" * 40
    JWTManager(app)
    basic = "Basic " + base64.b64encode(f"{USUARIO_DEMO}:{SENHA_DEMO}".encode()).decode()
    with app.app_context():
        token, expira = AuthService().autenticar(basic)
        assert token and expira
        claims = decode_token(token)
        assert claims["usuario"] == USUARIO_DEMO
        for rota in ("/acme", "/digital", "/upload"):
            assert rota in claims["rotas"]
        errada = "Basic " + base64.b64encode(f"{USUARIO_DEMO}:outra".encode()).decode()
        assert AuthService().autenticar(errada) == (None, None)


def test_login_mensagens_e_credencial_collectsys(hub):
    from src.infrastructure.repositories.sql_collectsys_repository import SqlCollectSysRepository
    from src.infrastructure.repositories.users_repository import Users_Repository

    repo = Users_Repository()
    achado = repo.buscar_usuario_por_email(f"{USUARIO_DEMO}@empresa.example")  # query real, schema APIAcme
    assert achado and achado["id"] >= 1
    # id escalar (`parametros = (id_usuario)`) e JOIN entre duas tabelas do schema APIAcme
    cred = SqlCollectSysRepository("srv", "DB_DESENVOLVIMENTO").obter_usuario_collectsys(2)
    assert cred["USUARIO"] and cred["SENHA"]
    # credencial por cedente (ids 7..10 do mapa de CollectSysCredentialsProvider)
    for id_usuario in (7, 8, 9, 10):
        assert SqlCollectSysRepository("srv", "DB_DESENVOLVIMENTO").obter_usuario_cedente(id_usuario)["USUARIO"]


def test_fluxo_whatsapp_twilio_e_infobip(hub):
    from src.infrastructure.repositories.cedente_repository import CarteiraRepository
    from src.infrastructure.repositories.sql_controle_envios_repository import ControleEnviosRepository
    from src.infrastructure.repositories.sql_infobip_repository import (
        InfobipNumeroRepository,
        InfobipTemplateRepository,
    )
    from src.infrastructure.repositories.sql_template_repository import NumeroRepository, TemplateRepository

    carteira = CarteiraRepository().buscar_por_id_cedente(81)
    assert carteira["nomeCedenteFormatado"] == "Banco Beta"
    sid = q("twilio", "SELECT SID_TEMPLATE FROM TB_TEMPLATES LIMIT 1")[0][0]
    tpl = TemplateRepository().buscar_por_sid(sid)
    assert tpl["sidTemplate"] == sid and tpl["corpos"] and tpl["variaveis"]
    for canal in ("negociacao", "preventivo"):
        assert NumeroRepository().buscar_numero(81, canal)["numero"]
    nome = q("infobip", "SELECT NOME_TEMPLATE FROM TB_TEMPLATES LIMIT 1")[0][0]
    assert InfobipTemplateRepository().buscar_por_nome(nome)["corpos"]
    assert InfobipNumeroRepository().buscar_numero(81, "negociacao", "Banco Beta")["numero"]
    contagens_dia = ControleEnviosRepository().obter_contagens_do_dia("TWILIO", ["x"])
    assert contagens_dia == {}


def test_fluxo_webhooks_sms_e_templates_meta(hub):
    from src.infrastructure.repositories.sql_sms_repository import SqlSmsInfobipRepository, SqlSmsRepository
    from src.infrastructure.repositories.sql_whatsapp_template_repository import SqlWhatsappTemplateRepository

    sms = SqlSmsRepository()
    antes = q("sinch", "SELECT COUNT(*) FROM TB_REGISTRO_SMS")[0][0]
    sms.registrar_disparo("campanha-demo", "11900000001", "ola")
    sms.salvar_raw({"a": 1}, {"b": 2})
    mid = q("sinch", "SELECT MESSAGE_ID FROM TB_REGISTRO_SMS WHERE MESSAGE_ID IS NOT NULL LIMIT 1")[0][0]
    assert sms.atualizar_status_por_msgid(mid, 2, "entregue") == 1
    assert sms.registrar_resposta(mid, "ok") == 1
    assert q("sinch", "SELECT COUNT(*) FROM TB_REGISTRO_SMS")[0][0] == antes + 1

    repo = SqlWhatsappTemplateRepository()
    todos = repo.listar_templates(filtro="todos")
    assert len(todos) >= 6
    ativos = repo.listar_templates(filtro="ativos")
    assert ativos and all(t["ATIVO"] == 1 and t["STATUS_TEMPLATE"] == "APROVADO" for t in ativos)
    um = repo.buscar_template_por_id(ativos[0]["ID_TEMPLATE"])
    assert um["BODY_TEXTO"]
    assert repo.buscar_template_por_nome_meta(um["NOME_TEMPLATE_META"], um["IDIOMA"])
    assert repo.listar_eventos_template(um["ID_TEMPLATE"]) is not None
    # escritas (criar/atualizar/excluir) usam SYSUTCDATETIME() e OUTPUT INSERTED: precisam de handler/tradutor

    # SqlSmsInfobipRepository.salvar_lote insere em infobip.TB_WEBHOOK com a coluna [TO]: o tradutor
    # emite TO sem aspas e o SQLite recusa (palavra reservada); precisa de handler/ajuste no tradutor.
    antes = q("infobip", "SELECT COUNT(*) FROM TB_WEBHOOK")[0][0]
    assert antes >= 20


def test_fluxo_acionamento(hub):
    from src.infrastructure.repositories.sql_acionamento_repository import (
        AcionamentoRepository,
        PortalAcordoRepository,
    )

    dia, destino, origem, cpf = q(
        "DB_CHATBOT",
        "SELECT substr(DATA_ENVIO,1,10), NUMERO_DESTINO, NUMERO_ORIGEM, CPF FROM TB_MENSAGENS WHERE CLIENTE = 1 LIMIT 1",
    )[0]
    repo = AcionamentoRepository()
    conversa = repo.pesquisar(destino, origem, None, dia, "false")["conversa"]
    assert conversa and all("MENSAGEM" in m for m in conversa)
    por_cpf = repo.pesquisar(None, None, cpf, dia, "false")["conversa"]  # ID_CONVERSA carrega o CPF
    assert por_cpf
    assert repo.salas(destino, origem, None, "false")["sala"]
    assert repo.salas(None, None, cpf, "true") is None or isinstance(repo.salas(None, None, cpf, "true"), dict)

    portal = PortalAcordoRepository()
    fila, dia_p, agente, sid = q(
        "DB_PORTALACORDO",
        "SELECT FILA, substr(DT_CRIACAO,1,10), IDENTIFY, CONVERSATION_SID FROM TB_CHAT_MENSAGENS "
        "WHERE IDENTIFY NOT LIKE 'web_%' LIMIT 1",
    )[0]
    assert portal.salas(fila, dia_p, agente)["sala"]
    assert agente in {a["IDENTIFY"] for a in portal.atendimento()["atendentes"]}
    assert len(portal.pesquisar(sid)["conversa"]) >= 4


def test_fluxo_email_do_cliente_collectsys(hub):
    from src.infrastructure.repositories.sql_email_collectsys import EmailCliente

    id_cliente = q("collectsys", "SELECT ID_CLIENTE FROM DEMO_CLIENTES ORDER BY ID_CLIENTE LIMIT 1")[0][0]
    repo = EmailCliente()
    emails = repo.busca_cliente_email(id_cliente)
    assert emails and emails[0]["NM_EMAIL"].endswith("@empresa.example")
    assert repo.troca_preferencia(0, id_cliente, emails[0]["ID_EMAIL"]) == 1
    assert repo.email_envio_boleto(id_cliente, "novo@empresa.example") == 1
    # remover_email usa `DELETE easycollector.dbo.T` (sem FROM): o tradutor nao cobre, precisa de handler


# ---------------------------------------------------------------------------
# tools/list_tables.py: toda tabela citada pelos repositorios tem lugar no schema
# ---------------------------------------------------------------------------
def _list_tables():
    import importlib.util

    caminho = Path(__file__).resolve().parents[2] / "tools" / "list_tables.py"
    spec = importlib.util.spec_from_file_location("list_tables", caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo.listar()


# fora dos fluxos principais do demo: easycollector (cargas/tarefas), Vega (DB_PROC/DB_248) e
# o catalogo do SQL Server (resolvido por handler).
SEM_TABELA_NO_DEMO = {
    ("DB_PROC", "FN_CONSULTA_CLIENTE_VEGA_V2"), ("DB_PROC", "TBL_CLIENTE"), ("DB_PROC", "TB_CLIENTE_EMAIL"),
    ("easycollector", "TB_CARGA"), ("easycollector", "TB_TAREFA"),
    ("DB_CHATBOT", "INFORMATION_SCHEMA.COLUMNS"),
}


def test_list_tables_e_schema_cobrem_as_tabelas_dos_repositorios():
    ensure_seeded()
    existentes = {(db.lower(), t.lower()) for (db, t) in contagens()}
    faltando = []
    for banco, tabelas in _list_tables().items():
        for tabela in tabelas:
            if (banco, tabela) in SEM_TABELA_NO_DEMO:
                continue
            schema, _, nome = tabela.rpartition(".")
            arquivo = schema or banco  # `twilio.TB_X` vive em twilio.sqlite3; sem schema, no proprio banco
            if (arquivo.lower(), nome.lower()) not in existentes:
                faltando.append((banco, tabela))
    assert faltando == []


# ---------------------------------------------------- ordem do commit / reset
class _ConProxy:
    def __init__(self, con, nome, log, falha):
        self._con, self._nome, self._log, self._falha = con, nome, log, falha

    def commit(self):
        if self._nome == self._falha:
            raise sqlite3.OperationalError("falha simulada no commit")
        self._log.append(self._nome)
        return self._con.commit()

    def __getattr__(self, item):
        return getattr(self._con, item)


def _espiar_commits(monkeypatch, falha=None):
    from src.infrastructure.demo import seed

    log, real = [], sqlite3.connect

    def fake(path, *a, **kw):
        return _ConProxy(real(path, *a, **kw), Path(path).stem, log, falha)

    monkeypatch.setattr(seed.sqlite3, "connect", fake)
    return log


def test_banco_do_marcador_commita_por_ultimo(monkeypatch):
    log = _espiar_commits(monkeypatch)
    ensure_seeded()
    assert log[-1] == "DB_DESENVOLVIMENTO"
    assert "collectsys" in log[:-1]


def test_falha_no_commit_de_outro_banco_nao_deixa_marcador(monkeypatch):
    from src.infrastructure.demo import seed

    pasta = demo_dir()
    _espiar_commits(monkeypatch, falha="collectsys")
    with pytest.raises(sqlite3.OperationalError):
        ensure_seeded()
    monkeypatch.undo()
    monkeypatch.setenv("DEMO_DIR", str(pasta))
    assert seed._semeado() is False


def test_reset_com_arquivo_aberto_da_mensagem_clara(monkeypatch):
    from src.infrastructure.demo.errors import DemoDatabaseError

    ensure_seeded()

    def nega(self, missing_ok=False):
        raise PermissionError(13, "em uso")

    monkeypatch.setattr(Path, "unlink", nega)
    with pytest.raises(DemoDatabaseError, match="feche o servidor demo"):
        ensure_seeded(reset=True)
