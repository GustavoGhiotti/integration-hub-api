# PROJETO — reescrever por projeto
"""Fakes dos canais de mensagem: Twilio, Infobip (WhatsApp), Meta (Graph) e o repasse ao Copilot.

Nada sai da maquina: cada envio vira um arquivo em `<demo>/outbox/<canal>/` (`write_outbox`) e
a resposta traz ids ficticios no formato que o hub le. (O SendGrid so entra no hub como
webhook de entrada; nao ha envio de e-mail por ele.)
"""
import json
import smtplib
import uuid
from urllib.parse import parse_qs

from ..http_fakes import FakeRequest, FakeResponse, fake_http
from ..outbox import write_outbox


def _id(prefixo: str = "") -> str:
    return f"{prefixo}{uuid.uuid4().hex}"


def _json_ou_vazio(req: FakeRequest) -> dict:
    if isinstance(req.json, dict):
        return req.json
    try:
        return json.loads(req.data) if req.data else {}
    except (TypeError, ValueError):
        return {}


# ------------------------------------------------------------------ Twilio
@fake_http("POST", r"api\.twilio\.com/2010-04-01/Accounts/[^/]+/Messages(\.json)?")
def twilio_enviar_mensagem(req: FakeRequest) -> FakeResponse:
    campos = {k: v[-1] for k, v in parse_qs(req.data or "").items()}
    sid = _id("SM")
    write_outbox("twilio", {"messageSid": sid, "requisicao": campos})
    return FakeResponse(201, json={
        "sid": sid,
        "status": "queued",
        "to": campos.get("To"),
        "from": campos.get("From"),
        "body": None,
        "error_code": None,
        "error_message": None,
        "num_segments": "1",
        "direction": "outbound-api",
        "api_version": "2010-04-01",
    })


# ----------------------------------------------------------------- Infobip
@fake_http("POST", r"infobip\.(exemplo\.invalid|com)/whatsapp/\d+/message/template")
def infobip_enviar_template(req: FakeRequest) -> FakeResponse:
    corpo = _json_ou_vazio(req)
    mensagens = []
    for msg in corpo.get("messages") or [{}]:
        message_id = _id()
        write_outbox("infobip", {"messageId": message_id, "mensagem": msg})
        mensagens.append({
            "to": msg.get("to"),
            "messageCount": 1,
            "messageId": message_id,
            "status": {
                "groupId": 1, "groupName": "PENDING", "id": 7, "name": "PENDING_ENROUTE",
                "description": "Message sent to next instance",
            },
        })
    return FakeResponse(200, json={"bulkId": _id(), "messages": mensagens})


# -------------------------------------------------------------------- Meta
@fake_http("POST", r"graph\.facebook\.com/[^/]+/[^/]+/message_templates")
def meta_submeter_template(req: FakeRequest) -> FakeResponse:
    corpo = _json_ou_vazio(req)
    template_id = str(uuid.uuid4().int)[:15]
    write_outbox("meta", {"templateIdMeta": template_id, "template": corpo})
    return FakeResponse(200, json={"id": template_id, "status": "PENDING", "category": corpo.get("category")})


# ----------------------------------------------------------------- Copilot
@fake_http("POST", r"copilot\.exemplo\.invalid")
def copilot_receber_webhook(req: FakeRequest) -> FakeResponse:
    try:
        carga = json.loads(req.data) if req.data else {}
    except (TypeError, ValueError):
        carga = {"bruto": req.data}
    write_outbox("copilot", carga if isinstance(carga, dict) else {"carga": carga})
    return FakeResponse(200, json={"ok": True})


# -------------------------------------------------------------------- SMTP
# O hub envia e-mail por `smtplib` (recuperacao de senha, Gmail). Nao e HTTP, entao o fake
# troca a classe do `smtplib`: a mensagem vai para `outbox/email/` e nada abre socket.


class FakeSMTP:
    def __init__(self, host=None, port=0, *args, **kwargs):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def ehlo(self, *a, **k):
        return (250, b"ok")

    helo = ehlo

    def starttls(self, *a, **k):
        return (220, b"ok")

    def login(self, *a, **k):
        return (235, b"ok")

    def send_message(self, msg, from_addr=None, to_addrs=None, *a, **k):
        try:
            parte = msg.get_body(("plain", "html"))
            corpo = parte.get_content() if parte is not None else msg.as_string()
        except Exception:
            corpo = msg.as_string()
        write_outbox("email", {
            "de": from_addr or msg["From"], "para": to_addrs or msg["To"],
            "assunto": msg["Subject"], "corpo": corpo,
        })
        return {}

    def sendmail(self, from_addr, to_addrs, msg, *a, **k):
        write_outbox("email", {"de": from_addr, "para": to_addrs, "mensagem": str(msg)})
        return {}

    def quit(self):
        return (221, b"bye")

    close = quit


def instalar_smtp_fake() -> None:
    # Os originais ficam no proprio `smtplib`: sobrevivem a um reload deste modulo.
    originais = smtplib.__dict__.setdefault("_demo_originais", {})
    for nome in ("SMTP", "SMTP_SSL"):
        originais.setdefault(nome, getattr(smtplib, nome))
        setattr(smtplib, nome, FakeSMTP)


def desinstalar_smtp_fake() -> None:
    for nome, original in smtplib.__dict__.pop("_demo_originais", {}).items():
        setattr(smtplib, nome, original)


instalar_smtp_fake()
