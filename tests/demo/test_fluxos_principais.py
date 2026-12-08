"""Fluxos principais do hub rodando no modo demo (SQLite + fakes), pelo client Flask de `create_app()`."""
import base64
import hashlib
import hmac
import json
import os
import re
import sqlite3
import sys
import threading
import time
from datetime import date, timedelta

import pytest

from src.infrastructure.demo import network_guard
from src.infrastructure.demo.errors import DemoNetworkBlocked
from src.infrastructure.demo.handlers import clear_handlers
from src.infrastructure.demo.http_fakes import uninstall_http_fakes
from src.infrastructure.demo.network_guard import uninstall_network_guard
from src.infrastructure.demo.seed import SENHA_DEMO, USUARIO_DEMO
from src.infrastructure.demo.settings import demo_dir

SENHA_ERRADA = SENHA_DEMO[::-1]
SENHA_NOVA = SENHA_DEMO + "-nova"
CREDOR_PIX = 3  # o hub so emite PIX pelo credor 3 (no seed: "Banco Eta")


def _parar_escritor_de_auditoria():
    """A thread de auditoria da API vive no processo todo e grava na pasta demo *atual*: sem parar,
    ela escreve no banco do teste seguinte (ou na pasta padrao, depois que o teste acaba)."""
    modulo = sys.modules.get("src.infrastructure.logging.api_audit")
    if modulo is None:
        return
    trilha = modulo.audit_trail
    trilha._stop_event.set()
    for t in threading.enumerate():
        if t.name == "api-audit-writer":
            t.join(timeout=10)
    trilha._stop_event = threading.Event()
    trilha._worker_started = False


@pytest.fixture(autouse=True)
def isolado(tmp_path):
    antes = dict(os.environ)
    os.environ["DEMO_DIR"] = str(tmp_path)
    for nome in ("DEMO_MODE", "DB_USER", "DB_PASSWORD", "JWT_SECRET", "BOT_AUTOSTART", "ENABLE_TELEGRAM_BOT"):
        os.environ.pop(nome, None)
    clear_handlers()
    yield tmp_path
    uninstall_http_fakes()
    uninstall_network_guard()
    _parar_escritor_de_auditoria()
    mensageria = sys.modules.get("src.infrastructure.demo.fakes.messaging")
    if mensageria:
        mensageria.desinstalar_smtp_fake()
    clear_handlers()
    os.environ.clear()
    os.environ.update(antes)


class Bloqueios(list):
    """`DemoNetworkBlocked` vistos neste teste. `esperar()` tira da conta os que o teste previa."""

    def esperar(self):
        previstos = list(self)
        self.clear()
        return previstos


@pytest.fixture(autouse=True)
def bloqueios(monkeypatch):
    """Cada teste confere a si mesmo: qualquer `DemoNetworkBlocked` que sobrar no fim reprova o teste."""
    vistos = Bloqueios()
    original = network_guard._check_host

    def registrando(host):
        try:
            original(host)
        except DemoNetworkBlocked as e:
            vistos.append(str(host))
            raise e

    monkeypatch.setattr(network_guard, "_check_host", registrando)
    yield vistos
    assert vistos == [], f"chamada externa bloqueada pela guarda de rede: {vistos}"


@pytest.fixture
def hub(bloqueios):
    from src.infrastructure.demo.bootstrap import enable_demo
    from src.infrastructure.demo import fakes

    enable_demo(reset=True)
    fakes.recarregar()
    from app import create_app
    from src.infrastructure.logging.api_audit import audit_trail

    audit_trail.flush_interval = 0.25  # o padrao e 3 s entre lotes
    app = create_app()
    app.testing = True
    return app.test_client()


# ------------------------------------------------------------------ helpers
def basic(usuario=USUARIO_DEMO, senha=SENHA_DEMO):
    return "Basic " + base64.b64encode(f"{usuario}:{senha}".encode()).decode()


@pytest.fixture
def auth(hub):
    resp = hub.get("/auth/token", headers={"Authorization": basic()})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    return {"Authorization": f"Bearer {resp.get_json()['token']}"}


def consulta(db, sql, params=()):
    con = sqlite3.connect(demo_dir() / f"{db}.sqlite3")
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def esperar(condicao, segundos=8.0):
    limite = time.time() + segundos
    while time.time() < limite:
        valor = condicao()
        if valor:
            return valor
        time.sleep(0.1)
    return condicao()


def cliente_com_credor(id_cedente):
    """CPF de um cliente do seed com contrato, sem acordo, naquele credor."""
    linha = consulta(
        "collectsys",
        "SELECT cl.CPF FROM DEMO_CONTRATOS c JOIN DEMO_CLIENTES cl ON cl.ID_CLIENTE = c.ID_CLIENTE "
        "WHERE c.ID_CEDENTE = ? AND c.ID_CONTRATO NOT IN (SELECT ID_CONTRATO FROM DEMO_ACORDOS) "
        "ORDER BY c.ID_CONTRATO LIMIT 1",
        (id_cedente,),
    )
    return linha[0][0]


def divida_do_credor(hub, auth, id_cedente):
    cpf = cliente_com_credor(id_cedente)
    resp = hub.get("/acme/obter-dividas-ativa", headers={**auth, "cpfCnpj": cpf})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    dividas = resp.get_json()["dividas"]
    credor = next(d for d in dividas if d["idCedente"] == id_cedente)
    contrato = (credor.get("Contratos") or credor.get("contratos"))[0]
    return credor, contrato


# --------------------------------------------------------------------- auth
def test_token(hub):
    resp = hub.get("/auth/token", headers={"Authorization": basic()})
    assert resp.status_code == 200
    assert resp.get_json()["token"]


def test_token_com_senha_errada(hub):
    resp = hub.get("/auth/token", headers={"Authorization": basic(senha=SENHA_ERRADA)})
    assert resp.status_code == 401


# ----------------------------------------------------------------- cobranca
def test_obter_dividas(hub, auth):
    cpf = consulta("collectsys", "SELECT CPF FROM DEMO_CLIENTES ORDER BY ID_CLIENTE LIMIT 1")[0][0]
    resp = hub.get("/acme/obter-dividas-ativa", headers={**auth, "cpfCnpj": cpf})
    corpo = resp.get_json()
    assert resp.status_code == 200, corpo
    assert corpo["dividas"]
    nomes = {d["cedente"] for d in corpo["dividas"]}
    assert nomes <= {"Banco Alfa", "Banco Beta", "Banco Gama", "Banco Delta", "Banco Zeta", "Banco Eta"}


@pytest.mark.parametrize("id_cedente", [51, 4, 65, 71, 81, 3], ids=["alfa", "gama", "delta", "zeta", "beta", "eta"])
def test_fluxo_acordo(hub, auth, id_cedente):
    """Cada credor do seed (cada um com a sua regra de negocio) fecha o acordo ate o boleto e o PIX."""
    credor, contrato = divida_do_credor(hub, auth, id_cedente)
    id_cliente, id_contrato = credor["idCliente"], contrato["idContrato"]

    resp = hub.get("/acme/propostas-parcelado", headers={**auth, "idCliente": str(id_cliente), "idContrato": str(id_contrato)})
    corpo = resp.get_json()
    assert resp.status_code == 200, corpo
    propostas = corpo["parcelamento"]["propostas"]
    assert propostas, corpo
    parcelada = max(propostas, key=lambda p: p["qtdParcelas"])
    assert parcelada["qtdParcelas"] > 1

    pedido = {
        "idCliente": id_cliente,
        "idContrato": id_contrato,
        "valorEntrada": parcelada["valorEntrada"],
        "parcelamento": parcelada["qtdParcelas"],
        "dataPagamento": (date.today() + timedelta(days=7)).isoformat(),
    }
    resp = hub.post("/acme/proposta-divida", headers=auth, json=pedido)
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["proposta"]["valorEntrada"] > 0

    resp = hub.post("/acme/formalizar", headers=auth, json=pedido)
    assert resp.status_code == 200, resp.get_json()
    id_acordo = resp.get_json()["idAcordo"]
    assert consulta("collectsys", "SELECT COUNT(*) FROM DEMO_ACORDO_PARCELAS WHERE ID_ACORDO = ?", (id_acordo,))[0][0] == parcelada["qtdParcelas"]

    linha = consulta("collectsys", "SELECT LINHA_DIGITAVEL FROM DEMO_ACORDO_PARCELAS WHERE ID_ACORDO = ? AND NR_PARCELA = 1", (id_acordo,))[0][0]
    if id_cedente != 81:  # o boleto do Beta sai por IMAP: ver test_boleto_beta_responde_501_limpo
        resp = hub.post("/acme/emitir-boleto", headers=auth, json={
            "idCliente": id_cliente, "idAcordo": id_acordo, "parcela": 1, "idCedente": id_cedente,
        })
        boleto = resp.get_json()["boleto"]
        assert resp.status_code == 200, boleto
        assert boleto["linhaDigitavel"] == linha
        assert boleto["urlBoleto"]

    resp = hub.post("/acme/emitir-pix", headers=auth, json={
        "cedente": credor["cedente"], "idCliente": id_cliente, "idAcordo": id_acordo, "idCedente": id_cedente,
    })
    if id_cedente == CREDOR_PIX:
        pix = resp.get_json()["dados"]["codigoPix"]
        assert resp.status_code == 200, pix
        assert pix.startswith("000201") and "br.gov.bcb.pix" in pix
    else:  # regra real do hub: so o credor 3 emite PIX; os outros recebem o erro de negocio, sem 500
        assert resp.status_code == 401, resp.get_data(as_text=True)
        assert resp.get_json() == {"status": False, "erro": "Codigo PIX indisponivel"}

    resp = hub.post("/acme/linha-digitavel", headers=auth, json={"idCliente": id_cliente, "idAcordo": id_acordo})
    assert resp.status_code == 200
    assert resp.get_json()["linhaDigitavel"] == linha


def test_auditoria_da_api_grava_no_logs_robos(hub):
    """As tres procedures [API].[SP_API_*] gravam em LOGS_ROBOS (sem elas o escritor tenta para sempre)."""
    resp = hub.get("/auth/token", headers={"Authorization": basic()})
    id_execucao = resp.headers["X-Request-ID"]
    linha = esperar(lambda: consulta(
        "LOGS_ROBOS",
        "SELECT ROTA, STATUS_HTTP, SUCESSO FROM TB_API_EXECUCAO WHERE ID_EXECUCAO = ? AND DT_FIM_UTC IS NOT NULL",
        (id_execucao,),
    ))
    assert linha == [("/auth/token", 200, 1)]


# ---------------------------------------------------------------- mensagens
def _arquivos_outbox(canal):
    pasta = demo_dir() / "outbox" / canal
    return sorted(pasta.glob("*.json")) if pasta.exists() else []


def _numero_cliente():
    return consulta("collectsys", "SELECT TELEFONE FROM DEMO_CLIENTES ORDER BY ID_CLIENTE LIMIT 1")[0][0]


def test_whatsapp_vai_para_outbox(hub, auth):
    sid_twilio = consulta("twilio", "SELECT SID_TEMPLATE FROM TB_TEMPLATES ORDER BY SID_TEMPLATE LIMIT 1")[0][0]
    nome_infobip = consulta("infobip", "SELECT SID_TEMPLATE FROM TB_TEMPLATES ORDER BY SID_TEMPLATE LIMIT 1")[0][0]
    canal = consulta("twilio", "SELECT CANAL FROM TB_NUMEROS WHERE ID_CEDENTE IS NOT NULL LIMIT 1")[0][0]
    id_cedente = consulta("twilio", "SELECT ID_CEDENTE FROM TB_NUMEROS WHERE CANAL = ? LIMIT 1", (canal,))[0][0]

    pedido = {"telefoneCliente": _numero_cliente(), "idCedente": id_cedente, "canal": canal, "variaveis": {}}

    resp = hub.post("/digital/twilio/envio-mensagens-whatsapp", headers=auth, json={**pedido, "sidTemplate": sid_twilio})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert len(_arquivos_outbox("twilio")) == 1

    id_cedente_i = consulta("infobip", "SELECT ID_CEDENTE FROM TB_NUMEROS LIMIT 1")[0][0]
    canal_i = consulta("infobip", "SELECT CANAL FROM TB_NUMEROS LIMIT 1")[0][0]
    resp = hub.post("/digital/infobip/envio-mensagens-whatsapp", headers=auth, json={
        **pedido, "idCedente": id_cedente_i, "canal": canal_i, "sidTemplate": nome_infobip,
    })
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert len(_arquivos_outbox("infobip")) == 1

    # o controle de envios (INFORMATION_SCHEMA + UPDATE com CROSS APPLY) foi gravado
    assert consulta("DB_CHATBOT", "SELECT COUNT(*) FROM TB_CONTROLE_ENVIOS_NUMERO WHERE MESSAGE_ID IS NOT NULL AND PROVEDOR IN ('TWILIO','INFOBIP') AND DATA_REFERENCIA = date('now','localtime')")[0][0] >= 2


# ----------------------------------------------------------------- webhooks
def _assinar(segredo, corpo: bytes) -> str:
    return "sha256=" + hmac.new(segredo.encode(), corpo, hashlib.sha256).hexdigest()


def test_webhooks(hub):
    # Infobip (SMS): vai para a fila e o worker grava em infobip.TB_WEBHOOK
    id_msg = "demo-infobip-msg-0001"
    corpo = {"results": [{
        "messageId": id_msg, "destination": "5511900000001", "from": "ACME",
        "sentAt": "2026-03-04T10:11:12.000+0000", "doneAt": "2026-03-04T10:11:14.000+0000",
        "status": {"groupName": "DELIVERED", "description": "Message delivered to handset"},
        "price": {"pricePerMessage": 0.05, "currency": "BRL"}, "error": {"name": "NO_ERROR"}, "smsCount": 1,
    }]}
    resp = hub.post("/infobip/webhook", json=corpo)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    linha = esperar(lambda: consulta("infobip", 'SELECT "TO", STATUS FROM TB_WEBHOOK WHERE ID_MENSAGEM = ?', (id_msg,)))
    assert linha == [("5511900000001", "DELIVERED")]

    # Sinch (SMS): grava o bruto e o registro
    resp = hub.post("/sms/callback", json={
        "event": "SMSMessageEvent", "id": "demo-sinch-msg-0001", "status": "Successful",
        "identity": {"type": "number", "endpoint": "5511900000002"}, "reference": "campanha-demo",
    })
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert consulta("sinch", "SELECT COUNT(*) FROM TB_REGISTRO_SMS WHERE MESSAGE_ID = 'demo-sinch-msg-0001'")[0][0] == 1
    assert consulta("sinch", "SELECT COUNT(*) FROM TB_REGISTRO_SMS_RAW WHERE BODY LIKE '%demo-sinch-msg-0001%'")[0][0] == 1

    # Meta: com assinatura valida; evento de template grava no SQLite e mensagem segue para o Copilot (outbox)
    from src.application.services.webhook_meta_service import WebhookMetaService

    segredo = WebhookMetaService().app_secret
    template = consulta("whatsapp", "SELECT NOME_TEMPLATE_META, IDIOMA FROM TB_WHATSAPP_TEMPLATES ORDER BY ID_TEMPLATE LIMIT 1")[0]
    evento = {"entry": [{"changes": [{"value": {
        "message_template_status_update": {"event": "APPROVED", "message_template_name": template[0], "language": template[1]},
        "messages": [{"id": "wamid.DEMO", "from": "5511900000003", "text": {"body": "oi"}}],
    }}]}]}
    bruto = json.dumps(evento).encode()
    antes = consulta("whatsapp", "SELECT COUNT(*) FROM TB_WHATSAPP_TEMPLATE_EVENTOS WHERE ORIGEM_EVENTO = 'META'")[0][0]
    resp = hub.post("/monitoria-whatsapp/webhook/meta", data=bruto,
                    headers={"Content-Type": "application/json", "X-Hub-Signature-256": _assinar(segredo, bruto)})
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["encaminhado_copilot"] is True
    assert consulta("whatsapp", "SELECT COUNT(*) FROM TB_WHATSAPP_TEMPLATE_EVENTOS WHERE ORIGEM_EVENTO = 'META'")[0][0] == antes + 1
    assert len(_arquivos_outbox("copilot")) == 1

    # assinatura invalida continua sendo recusada
    assert hub.post("/monitoria-whatsapp/webhook/meta", data=bruto,
                    headers={"Content-Type": "application/json", "X-Hub-Signature-256": "sha256=0"}).status_code == 403


def test_templates_crud(hub):
    from src.shared.utils import env_load

    cab = {"X-Internal-Token": env_load.API_SISTEMA_ACME_INTERNAL_TOKEN}
    base = "/monitoria-whatsapp/api/whatsapp/templates"
    novo = {
        "nome_interno": "Aviso de acordo demo", "nome_template_meta": "aviso_acordo_demo", "idioma": "pt_BR",
        "categoria_meta": "UTILITY", "body_texto": "Ola {{1}}, seu acordo foi registrado.", "criado_por": "demo",
    }
    assert hub.post(base, json=novo).status_code == 403  # sem o token interno

    resp = hub.post(base, headers=cab, json=novo)
    assert resp.status_code == 201, resp.get_json()
    id_template = resp.get_json()["id_template"]

    assert hub.get(f"{base}/{id_template}", headers=cab).status_code == 200
    listados = hub.get(base, headers=cab).get_json()
    assert any(t.get("id_template") == id_template or t.get("ID_TEMPLATE") == id_template for t in _lista(listados))

    atualizado = {**novo, "body_texto": "Ola {{1}}, seu acordo foi atualizado."}
    resp = hub.put(f"{base}/{id_template}", headers=cab, json=atualizado)
    assert resp.status_code == 200, resp.get_json()

    resp = hub.post(f"{base}/{id_template}/submeter-meta", headers=cab)
    assert resp.status_code == 200, resp.get_json()
    assert len(_arquivos_outbox("meta")) == 1

    resp = hub.delete(f"{base}/{id_template}", headers=cab)
    assert resp.status_code in (200, 400), resp.get_json()  # submetido: a regra de negocio impede excluir


def _lista(corpo):
    if isinstance(corpo, list):
        return corpo
    for chave in ("templates", "itens", "dados", "data"):
        if isinstance(corpo.get(chave), list):
            return corpo[chave]
    return []


# ---------------------------------------------------------------- acionamento
def test_acionamento(hub, auth):
    destino, origem, dia = consulta(
        "DB_CHATBOT", "SELECT NUMERO_DESTINO, NUMERO_ORIGEM, date(DATA_ENVIO) FROM TB_MENSAGENS ORDER BY ID LIMIT 1"
    )[0]
    base = "/api/acionamento"
    busca = {"NUMERO_DESTINO": destino, "NUMERO_ORIGEM": origem}

    resp = hub.get(f"{base}/pesquisar", headers=auth, query_string={**busca, "DATA_ENVIO": dia, "USUARIO": "false"})
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["data"]["conversa"]

    resp = hub.get(f"{base}/salas", headers=auth, query_string={**busca, "USUARIO": "false"})
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["data"]["sala"]

    fila, atendente, dia_portal, sala = consulta(
        "DB_PORTALACORDO",
        "SELECT FILA, IDENTIFY, date(DT_CRIACAO), CONVERSATION_SID FROM TB_CHAT_MENSAGENS "
        "WHERE IDENTIFY NOT LIKE 'CH%' AND IDENTIFY NOT LIKE 'web_%' AND FILA IS NOT NULL ORDER BY ID LIMIT 1",
    )[0]
    resp = hub.get(f"{base}/conversas", headers=auth, query_string={"FILA": fila, "ATENDENTE": atendente, "DATA": dia_portal})
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["data"]["sala"]

    resp = hub.get(f"{base}/mensagens", headers=auth, query_string={"ID_CONVERSA": sala})
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["data"]["conversa"]

    resp = hub.get(f"{base}/atendentes", headers=auth)
    assert resp.status_code == 200 and resp.get_json()["data"]["atendentes"]


# ----------------------------------------------------------- login mensagens
def test_mensagens_login(hub):
    resp = hub.post("/api/mensagens/login", json={"username": USUARIO_DEMO, "password": SENHA_DEMO})
    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json()["data"]["token"]
    assert hub.post("/api/mensagens/login", json={"username": USUARIO_DEMO, "password": SENHA_ERRADA}).status_code == 401


def test_recuperar_senha_do_codigo_ao_login(hub):
    """salvar_token (INSERT ... SELECT top 1), SYSUTCDATETIME, e-mail no outbox e UPDATE da senha."""
    email = consulta("APIAcme", "SELECT EMAIL FROM TB_LOGIN_MENSAGENS WHERE USERNAME = ?", (USUARIO_DEMO,))[0][0]
    resp = hub.post("/api/mensagens/recuperar-senha", json={"email": email})
    assert resp.status_code == 200, resp.get_json()
    mails = _arquivos_outbox("email")
    assert len(mails) == 1 and email in mails[0].read_text(encoding="utf-8")
    codigo = re.search(r">\s*([0-9]{6})\s*<", json.loads(mails[0].read_text(encoding="utf-8"))["corpo"]).group(1)

    assert hub.post("/api/mensagens/validar-codigo", json={"email": email, "codigo": codigo}).status_code == 200
    assert hub.post("/api/mensagens/validar-codigo", json={"email": email, "codigo": "000000"}).status_code == 400

    resp = hub.post("/api/mensagens/redefinir-senha", json={"email": email, "codigo": codigo, "password": SENHA_NOVA})
    assert resp.status_code == 200, resp.get_json()
    assert hub.post("/api/mensagens/login", json={"username": USUARIO_DEMO, "password": SENHA_NOVA}).status_code == 200


def test_queries_com_handler_ou_traducao_especifica(hub):
    from src.infrastructure.repositories.sql_auth_token import AuthAPI
    from src.infrastructure.repositories.sql_email_collectsys import EmailCliente
    from src.infrastructure.repositories.sql_template_repository import TemplateRepository

    # OPEN SYMMETRIC KEY / DecryptByKey (token legado)
    assert AuthAPI().obter_token("demo-token") == [{"USUARIO": USUARIO_DEMO, "SENHA": SENHA_DEMO}]
    assert AuthAPI().obter_token("outro") == []

    # DELETE sem FROM (e INSERT/UPDATE do fluxo Beta)
    emails = EmailCliente()
    id_cliente = consulta("easycollector", "SELECT ID_CLIENTE FROM TB_CLIENTE_EMAIL LIMIT 1")[0][0]
    emails.email_envio_boleto(id_cliente, "temporario@empresa.example")
    assert consulta("easycollector", "SELECT COUNT(*) FROM TB_CLIENTE_EMAIL WHERE NM_EMAIL = 'temporario@empresa.example'")[0][0] == 1
    emails.remover_email(id_cliente, "temporario@empresa.example")
    assert consulta("easycollector", "SELECT COUNT(*) FROM TB_CLIENTE_EMAIL WHERE NM_EMAIL = 'temporario@empresa.example'")[0][0] == 0

    # MERGE (sincronia de templates Twilio): insere e depois atualiza o mesmo SID
    modelo = {
        "sid_template": "HXdemo0000000000000000000000000001", "nome_template": "aviso_demo", "lingua": "pt_BR",
        "criado_em": None, "variaveis": {"1": "nome"}, "tipos": ["twilio/text"], "corpos": {"1": "Ola {{1}}"},
        "acoes": None, "media": None, "titulos": None, "subtitulos": None,
        "status_aprovacao": "approved", "motivo_rejeicao": None, "data_aprovacao": None,
    }
    repo = TemplateRepository()
    repo.salvar_ou_atualizar(modelo)
    repo.salvar_ou_atualizar({**modelo, "nome_template": "aviso_demo_v2"})
    assert consulta("twilio", "SELECT NOME_TEMPLATE FROM TB_TEMPLATES WHERE SID_TEMPLATE = ?", (modelo["sid_template"],)) == [("aviso_demo_v2",)]
    assert repo.buscar_por_sid(modelo["sid_template"])["nomeTemplate"] == "aviso_demo_v2"


# --------------------------------------------------------------------- upload
def test_upload(hub, auth):
    import io

    pdf = io.BytesIO(b"%PDF-1.4\nconteudo ficticio\n%%EOF\n")
    resp = hub.post("/upload/upload-arquivo", headers=auth, data={"file": (pdf, "boleto.pdf")},
                    content_type="multipart/form-data")
    assert resp.status_code == 200, resp.get_json()
    salvos = list((demo_dir() / "uploads").glob("*.pdf"))
    assert len(salvos) == 1 and salvos[0].read_bytes().startswith(b"%PDF")


# ------------------------------------------------------------ rotas secundarias
@pytest.mark.parametrize("metodo, rota", [
    ("post", "/ad/desbloqueiaUsuario"),
    ("get", "/hvoice/obter-metadados"),
    ("post", "/easycollector/status"),
    ("post", "/gmail/email/enviar"),
    ("post", "/gmail/chat/enviar"),
])
def test_rotas_secundarias_respondem_501_limpo(hub, auth, metodo, rota):
    resp = getattr(hub, metodo)(rota, headers=auth, json={})
    assert resp.status_code == 501
    assert resp.get_json() == {"erro": "indisponível na demo"}


def test_boleto_beta_responde_501_limpo(hub, auth, bloqueios):
    """O boleto Beta le o PDF por IMAP (sem fake): o bloqueio de rede vira 501, nunca 500."""
    credor, contrato = divida_do_credor(hub, auth, 81)
    acordo = consulta("collectsys", "SELECT ID_ACORDO FROM DEMO_ACORDOS WHERE ID_CEDENTE = 81 LIMIT 1")
    id_acordo = acordo[0][0] if acordo else 30000001
    resp = hub.post("/acme/emitir-boleto", headers=auth, json={
        "idCliente": credor["idCliente"], "idAcordo": id_acordo, "parcela": 1, "idCedente": 81,
    })
    assert resp.status_code == 501, resp.get_data(as_text=True)
    assert bloqueios.esperar(), "o IMAP deveria ter batido na guarda de rede"


def test_rota_inexistente_do_collectsys_responde_501(hub, auth):
    resp = hub.post("/acme/tabular", headers=auth, json={
        "cedente": "Banco Gama", "idCliente": 10000002, "idAcao": 1, "descricaoAcao": "x", "telefone": "11900000000",
    })
    assert resp.status_code == 501


# ----------------------------------------------------------- sem rede externa
def test_nenhuma_chamada_externa(hub, auth, bloqueios):
    """Alem da conferencia de cada teste (fixture autouse `bloqueios`), um fluxo explicito sem bloqueio."""
    cpf = consulta("collectsys", "SELECT CPF FROM DEMO_CLIENTES ORDER BY ID_CLIENTE LIMIT 1")[0][0]
    assert hub.get("/acme/obter-dividas-ativa", headers={**auth, "cpfCnpj": cpf}).status_code == 200
    assert bloqueios == []
