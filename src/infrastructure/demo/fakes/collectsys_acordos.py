# PROJETO — reescrever por projeto
"""Fake do SOAP de cobranca, parte de acordos: formalizar, consultar acordo/faturas e emitir boleto."""
import re
from contextlib import closing
from datetime import date

from ..http_fakes import FakeRequest, FakeResponse
from .collectsys_comum import (
    PDF_DEMO,
    campo,
    data,
    db,
    digitos,
    erro,
    inteiro,
    pix_copia_e_cola,
    resolver,
    resposta,
    total_das_dividas,
)

# ---------------------------------------------------------------- acordos
def _proximo_id_acordo(con) -> int:
    return (con.execute("SELECT MAX(ID_ACORDO) FROM DEMO_ACORDOS").fetchone()[0] or 30000000) + 1


def _confirmar_acordo(req: FakeRequest) -> FakeResponse:
    op = "ConfirmarAcordo"
    acordo_xml = campo(req.data, "acordoXml")
    id_virtual = inteiro(req.data, "idCliente")
    parcelas = re.findall(
        r"<ParcelaAcordo>.*?<Parcela>(\d+)</Parcela>.*?<ValorParcela>([\d.]+)</ValorParcela>"
        r".*?<DataParcela>(\d{4}-\d{2}-\d{2})",
        acordo_xml,
        re.DOTALL,
    )
    id_contrato = inteiro(acordo_xml, "IdContrato")
    with closing(db()) as con:
        cliente, id_cedente = resolver(con, id_virtual)
        if cliente is None or not parcelas or not id_contrato:
            return erro(op, "Acordo inválido: não foi possível formalizar.")
        id_acordo = _proximo_id_acordo(con)
        valores = [float(v) for _, v, _ in parcelas]
        con.execute(
            "INSERT INTO DEMO_ACORDOS (ID_ACORDO, ID_CLIENTE, ID_CONTRATO, ID_CEDENTE, VL_ENTRADA, QT_PARCELAS,"
            " VL_TOTAL, DT_ACORDO, STATUS) VALUES (?,?,?,?,?,?,?,?, 'ATIVO')",
            (id_acordo, cliente["ID_CLIENTE"], id_contrato, id_cedente, valores[0], len(valores),
             round(sum(valores), 2), date.today().isoformat()),
        )
        for numero, valor, vencimento in parcelas:
            con.execute(
                "INSERT INTO DEMO_ACORDO_PARCELAS (ID_ACORDO, NR_PARCELA, VALOR, DT_VENCIMENTO, LINHA_DIGITAVEL,"
                " PIX_COPIA_COLA, STATUS) VALUES (?,?,?,?,?,?, 'ABERTA')",
                (id_acordo, int(numero), float(valor), vencimento, digitos(f"{id_acordo}:{numero}", 47),
                 pix_copia_e_cola(id_acordo, int(numero), None)),
            )
        con.commit()
    return resposta(op, str(id_acordo))


def _acordo(con, id_acordo: int):
    return con.execute("SELECT * FROM DEMO_ACORDOS WHERE ID_ACORDO = ?", (id_acordo,)).fetchone()


def _parcelas_do_acordo(con, id_acordo: int):
    return con.execute(
        "SELECT * FROM DEMO_ACORDO_PARCELAS WHERE ID_ACORDO = ? ORDER BY NR_PARCELA", (id_acordo,)
    ).fetchall()


def _consultar_acordo(req: FakeRequest) -> FakeResponse:
    op = "ConsultarAcordo"
    id_acordo = inteiro(req.data, "idAcordo")
    with closing(db()) as con:
        acordo = _acordo(con, id_acordo)
        if acordo is None:
            return erro(op, "Acordo não encontrado.")
        parcelas = _parcelas_do_acordo(con, id_acordo)
    aberta = next((p for p in parcelas if p["STATUS"] == "ABERTA"), parcelas[0])
    pix = pix_copia_e_cola(id_acordo, aberta["NR_PARCELA"], aberta["PIX_COPIA_COLA"])
    return resposta(
        op,
        f"<Acordo><IdAcordo>{id_acordo}</IdAcordo><IdContrato>{acordo['ID_CONTRATO']}</IdContrato>"
        f"<Plano>{acordo['QT_PARCELAS']}</Plano><ValorTotal>{acordo['VL_TOTAL']}</ValorTotal>"
        "<DetalhesAcordo><AcordoDetalhe><Nome>PIX COPIA COLA</Nome>"
        f"<Valor>{pix}</Valor></AcordoDetalhe></DetalhesAcordo></Acordo>",
    )


def _consultar_acordo_faturas(req: FakeRequest) -> FakeResponse:
    op = "ConsultarAcordoFaturas"
    id_acordo = inteiro(req.data, "idAcordo")
    with closing(db()) as con:
        acordo = _acordo(con, id_acordo)
        if acordo is None:
            return erro(op, "Acordo não encontrado.")
        parcelas = _parcelas_do_acordo(con, id_acordo)
    hoje = date.today()
    faturas = ""
    for p in parcelas:
        atraso = max((hoje - date.fromisoformat(p["DT_VENCIMENTO"])).days, 0) if p["STATUS"] == "ABERTA" else 0
        faturas += (
            f"<Fatura><Parcela>{p['NR_PARCELA']}</Parcela><ValorParcela>{p['VALOR']}</ValorParcela>"
            f"<DataParcela>{data(p['DT_VENCIMENTO'])}</DataParcela><Atraso>{atraso}</Atraso>"
            f"<LinhaDigitavel>{p['LINHA_DIGITAVEL']}</LinhaDigitavel></Fatura>"
        )
    return resposta(
        op,
        f"<Acordo><IdAcordo>{id_acordo}</IdAcordo><IdContrato>{acordo['ID_CONTRATO']}</IdContrato>"
        f"<Faturas>{faturas}</Faturas></Acordo>",
    )


def _emitir_boleto(req: FakeRequest) -> FakeResponse:
    op = "EmitirBoleto"
    id_acordo = inteiro(req.data, "idAcordo")
    numero = inteiro(req.data, "parcela", 1)
    with closing(db()) as con:
        parcela = con.execute(
            "SELECT * FROM DEMO_ACORDO_PARCELAS WHERE ID_ACORDO = ? AND NR_PARCELA = ?", (id_acordo, numero)
        ).fetchone()
    if parcela is None:
        return erro(op, "Acordo ou parcela não encontrados.")
    return resposta(
        op,
        f"<Boleto><LINHA_DIGITAVEL>{parcela['LINHA_DIGITAVEL']}</LINHA_DIGITAVEL>"
        f"<VALOR_DOCUMENTO>{str(parcela['VALOR']).replace('.', ',')}</VALOR_DOCUMENTO>"
        f"<BOLETOEMBASE64>{PDF_DEMO}</BOLETOEMBASE64></Boleto>",
    )


def _emitir_boleto_original(req: FakeRequest) -> FakeResponse:
    op = "EmitirBoletoOriginal"
    with closing(db()) as con:
        total, id_contrato, _ = total_das_dividas(con, campo(req.data, "dividaXml"))
    if not id_contrato:
        return erro(op, "Nenhuma dívida foi informada para o boleto.")
    return resposta(
        op,
        f"<Boleto><LINHA_DIGITAVEL>{digitos(f'original:{id_contrato}', 47)}</LINHA_DIGITAVEL>"
        f"<VALOR_DOCUMENTO>{str(total).replace('.', ',')}</VALOR_DOCUMENTO>"
        f"<BOLETOEMBASE64>{PDF_DEMO}</BOLETOEMBASE64></Boleto>",
    )


OPERACOES = {
    "ConfirmarAcordo": _confirmar_acordo,
    "ConsultarAcordo": _consultar_acordo,
    "ConsultarAcordoFaturas": _consultar_acordo_faturas,
    "EmitirBoleto": _emitir_boleto,
    "EmitirBoletoOriginal": _emitir_boleto_original,
}
