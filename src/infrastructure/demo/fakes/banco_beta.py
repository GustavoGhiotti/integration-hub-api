# PROJETO — reescrever por projeto
"""Fake do Banco Beta (token e emissao direta de boleto).

O hub so aponta para `api.bancobeta.com.br` em codigo de apoio (`external/banco_beta`), que
nenhuma rota registrada usa; o boleto Beta que a API emite hoje sai pelo sistema de cobranca
e por e-mail (IMAP), este ultimo sem fake: responde 501 na demo. Fica o minimo para que uma
chamada direta nao saia da maquina: token e boleto ficticios.
"""
import uuid

from ..http_fakes import FakeRequest, FakeResponse, fake_http
from ..outbox import write_outbox


@fake_http("POST", r"api\.bancobeta\.com\.br/.*/(token|oauth)")
def beta_token(req: FakeRequest) -> FakeResponse:
    acesso = f"demo-{uuid.uuid4().hex}"
    corpo = dict([("access_token", acesso), ("token_type", "Bearer"), ("expires_in", 3600)])
    return FakeResponse(200, json=corpo)


@fake_http("POST", r"api\.bancobeta\.com\.br/v1/.*boleto")
def beta_boleto(req: FakeRequest) -> FakeResponse:
    numero = uuid.uuid4().int
    linha = str(numero).zfill(47)[:47]
    write_outbox("banco_beta", {"linhaDigitavel": linha, "url": req.url})
    return FakeResponse(200, json={"linhaDigitavel": linha, "boletoEmBase64": None})
