# PROJETO — reescrever por projeto
"""Base comum dos fakes do SOAP de cobranca: acesso ao seed, parsing do pedido e envelope da resposta.

Ids: no sistema real cada credor tem o seu proprio cadastro do cliente. No seed um cliente
pode ter contratos de dois credores; o segundo credor ganha o id `ID_CLIENTE + 50_000_000`
(ainda com 8 digitos), para cada chamada por `idCliente` enxergar um credor so.
"""
import base64
import hashlib
import re
import sqlite3
from html import escape

from ..http_fakes import FakeResponse
from ..settings import demo_dir

NS = "http://soap.collectsys.example/easycollectorws/"
OFFSET_CREDOR = 50_000_000
DESCONTO = 0.70  # proposta = 70% do valor atualizado (mesma conta do seed)
PLANO_MAXIMO = 12
PDF_DEMO = base64.b64encode(
    b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
).decode()

NAO_ENCONTRADO_CPF = "Nenhum cliente localizado com este CPFCNPJ."
NAO_ENCONTRADO_ID = "Cliente não localizado."


# ------------------------------------------------------------------ helpers
def db() -> sqlite3.Connection:
    con = sqlite3.connect(demo_dir() / "collectsys.sqlite3")
    con.row_factory = sqlite3.Row
    return con


def campo(xml: str, nome: str, padrao: str = "") -> str:
    m = re.search(rf"<{nome}>\s*(.*?)\s*</{nome}>", xml or "", re.DOTALL | re.IGNORECASE)
    if not m:
        return padrao
    return m.group(1).replace("<![CDATA[", "").replace("]]>", "")


def inteiro(xml: str, nome: str, padrao: int = 0) -> int:
    try:
        return int(campo(xml, nome, str(padrao)))
    except ValueError:
        return padrao


def resposta(operacao: str, interno: str) -> FakeResponse:
    texto = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">'
        f'<soap:Body><{operacao}Response xmlns="{NS}"><{operacao}Result>{escape(interno, quote=False)}'
        f"</{operacao}Result></{operacao}Response></soap:Body></soap:Envelope>"
    )
    return FakeResponse(200, text=texto, headers={"Content-Type": "text/xml; charset=utf-8"})


def erro(operacao: str, mensagem: str) -> FakeResponse:
    return resposta(operacao, f"<RetornoErro><Mensagem>{mensagem}</Mensagem></RetornoErro>")


def data(valor) -> str:
    return f"{valor}T00:00:00"


def virtual(id_cliente: int, indice: int) -> int:
    return id_cliente + OFFSET_CREDOR * indice


def credores_do_cliente(con, id_cliente: int) -> list[int]:
    linhas = con.execute(
        "SELECT ID_CEDENTE FROM DEMO_CONTRATOS WHERE ID_CLIENTE = ? ORDER BY ID_CONTRATO", (id_cliente,)
    ).fetchall()
    return list(dict.fromkeys(r["ID_CEDENTE"] for r in linhas))


def resolver(con, id_virtual: int):
    """(cliente, id_cedente) do id enviado pelo hub; (None, None) se nao existe."""
    indice, id_real = divmod(int(id_virtual), OFFSET_CREDOR)
    cliente = con.execute("SELECT * FROM DEMO_CLIENTES WHERE ID_CLIENTE = ?", (id_real,)).fetchone()
    if cliente is None:
        return None, None
    credores = credores_do_cliente(con, id_real)
    if indice >= len(credores):
        return None, None
    return cliente, credores[indice]


def nome_credor(con, id_cedente: int) -> str:
    linha = con.execute("SELECT NOME FROM DEMO_CREDORES WHERE ID_CEDENTE = ?", (id_cedente,)).fetchone()
    return linha["NOME"] if linha else f"Credor {id_cedente}"


def digitos(semente: str, tamanho: int) -> str:
    saida, i = "", 0
    while len(saida) < tamanho:
        saida += "".join(c for c in hashlib.sha256(f"{semente}:{i}".encode()).hexdigest() if c.isdigit())
        i += 1
    return saida[:tamanho]


def pix_copia_e_cola(id_acordo: int, parcela: int, armazenado: str | None) -> str:
    """Copia-e-cola ficticio no formato que o hub reconhece (000201 ... br.gov.bcb.pix)."""
    if armazenado and "br.gov.bcb.pix" in armazenado:
        return armazenado
    corpo = f"DEMO{id_acordo}{parcela:02d}"
    return f"00020126360014br.gov.bcb.pix0114{corpo}520400005303986{(armazenado or '')[-30:]}5802BR6304DEMO"



# --------------------------------------------------------------- calculo
def total_das_dividas(con, divida_xml: str) -> tuple[float, int, int]:
    """(valor da proposta, id do contrato, id do credor) a partir do XML de dividas enviado."""
    ids = list(dict.fromkeys(int(i) for i in re.findall(r"<IdContrato>(\d+)</IdContrato>", divida_xml or "")))
    total, id_cedente = 0.0, 0
    for id_contrato in ids:
        contrato = con.execute("SELECT * FROM DEMO_CONTRATOS WHERE ID_CONTRATO = ?", (id_contrato,)).fetchone()
        if contrato:
            total += contrato["VL_ATUAL"] * DESCONTO
            id_cedente = contrato["ID_CEDENTE"]
    return round(total, 2), (ids[0] if ids else 0), id_cedente
