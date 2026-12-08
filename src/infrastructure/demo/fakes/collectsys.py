# PROJETO — reescrever por projeto
"""Fake do SOAP do sistema de cobranca (easycollectorWs.asmx): dividas, cliente, calculo e despacho.

O hub fala com o servico por `requests.post(url?op=<Operacao>, data=<soap>)` e le o resultado como
texto, trocando `&lt;`/`&gt;` por `<`/`>`. Cada operacao devolve o XML que os parsers do hub esperam
(`extrair_tag`/`extrair_array`), lendo as tabelas DEMO_* do seed. Acordos e boletos ficam em
`collectsys_acordos.py`; a base (seed, parsing, envelope) em `collectsys_comum.py`.
"""
import re
from contextlib import closing
from datetime import date, timedelta

from ..errors import DemoNotCovered
from ..http_fakes import FakeRequest, FakeResponse, fake_http
from . import collectsys_acordos
from .collectsys_comum import (
    NAO_ENCONTRADO_CPF,
    NAO_ENCONTRADO_ID,
    PLANO_MAXIMO,
    campo,
    credores_do_cliente,
    data,
    db,
    erro,
    inteiro,
    nome_credor,
    resolver,
    resposta,
    total_das_dividas,
    virtual,
)


# --------------------------------------------------------------- dividas
def _tags_divida(con, contrato, cliente_virtual: int, nome_credor: str) -> str:
    vencimento = data(contrato["DT_VENCIMENTO"])
    return (
        "<DividaAtiva><Marcado>false</Marcado><TipoDivida>Original</TipoDivida>"
        f"<Identificador>{contrato['NR_CONTRATO']}</Identificador>"
        "<NumeroPrestacao>1</NumeroPrestacao>"
        f"<DataVencimento>{vencimento}</DataVencimento>"
        f"<ValorDividaIntegral>{contrato['VL_ORIGINAL']}</ValorDividaIntegral>"
        f"<ValorDividaCalculo>{contrato['VL_ORIGINAL']}</ValorDividaCalculo>"
        f"<ValorAtualizado>{contrato['VL_ATUAL']}</ValorAtualizado>"
        f"<Atraso>{contrato['DIAS_ATRASO']}</Atraso>"
        f"<IdCliente>{cliente_virtual}</IdCliente>"
        f"<IdContrato>{contrato['ID_CONTRATO']}</IdContrato>"
        f"<IdDivida>{contrato['ID_CONTRATO']}</IdDivida>"
        "<IdAcordo>0</IdAcordo><IdFatura>0</IdFatura>"
        f"<DividaCedente>{contrato['NR_CONTRATO']}</DividaCedente>"
        f"<IdCedente>{contrato['ID_CEDENTE']}</IdCedente>"
        f"<NmCedente>{nome_credor}</NmCedente>"
        f"<NmProduto>{contrato['PRODUTO']}</NmProduto>"
        "</DividaAtiva>"
    )


def _tags_parcela_acordo(con, acordo, parcela, cliente_virtual: int, nome_credor: str) -> str:
    return (
        "<DividaAtiva><Marcado>false</Marcado><TipoDivida>ParcelaAcordo</TipoDivida>"
        f"<NumeroPrestacao>{parcela['NR_PARCELA']}</NumeroPrestacao>"
        f"<DataVencimento>{data(parcela['DT_VENCIMENTO'])}</DataVencimento>"
        f"<ValorAtualizado>{parcela['VALOR']}</ValorAtualizado>"
        "<Atraso>0</Atraso>"
        f"<IdCliente>{cliente_virtual}</IdCliente>"
        f"<IdContrato>{acordo['ID_CONTRATO']}</IdContrato>"
        f"<IdAcordo>{acordo['ID_ACORDO']}</IdAcordo>"
        f"<IdCedente>{acordo['ID_CEDENTE']}</IdCedente>"
        f"<NmCedente>{nome_credor}</NmCedente>"
        "</DividaAtiva>"
    )


def _dividas_do_credor(con, cliente, id_cedente: int, cliente_virtual: int) -> str:
    """Contratos do cliente naquele credor; o que ja tem acordo ativo vira `ParcelaAcordo`."""
    nome = nome_credor(con, id_cedente)
    linhas = ""
    contratos = con.execute(
        "SELECT * FROM DEMO_CONTRATOS WHERE ID_CLIENTE = ? AND ID_CEDENTE = ? AND STATUS = 'ATIVO' ORDER BY ID_CONTRATO",
        (cliente["ID_CLIENTE"], id_cedente),
    ).fetchall()
    for contrato in contratos:
        acordo = con.execute(
            "SELECT * FROM DEMO_ACORDOS WHERE ID_CONTRATO = ? AND STATUS = 'ATIVO' ORDER BY ID_ACORDO DESC",
            (contrato["ID_CONTRATO"],),
        ).fetchone()
        parcela = None
        if acordo:
            parcela = con.execute(
                "SELECT * FROM DEMO_ACORDO_PARCELAS WHERE ID_ACORDO = ? AND STATUS = 'ABERTA' ORDER BY NR_PARCELA",
                (acordo["ID_ACORDO"],),
            ).fetchone()
        if acordo and parcela:
            linhas += _tags_parcela_acordo(con, acordo, parcela, cliente_virtual, nome)
        elif not acordo:
            linhas += _tags_divida(con, contrato, cliente_virtual, nome)
    return linhas


def _eh_vega(req: FakeRequest) -> bool:
    return "10.0.0.18" in req.url


def _obter_divida_por_cpf(req: FakeRequest) -> FakeResponse:
    op = "ObterDividaAtivaPorCPF"
    if _eh_vega(req):
        return resposta(op, NAO_ENCONTRADO_CPF)
    cpf = re.sub(r"\D", "", campo(req.data, "cpfCnpj"))
    with closing(db()) as con:
        cliente = con.execute("SELECT * FROM DEMO_CLIENTES WHERE CPF = ?", (cpf,)).fetchone()
        if cliente is None:
            return resposta(op, NAO_ENCONTRADO_CPF)
        linhas = ""
        for indice, id_cedente in enumerate(credores_do_cliente(con, cliente["ID_CLIENTE"])):
            linhas += _dividas_do_credor(con, cliente, id_cedente, virtual(cliente["ID_CLIENTE"], indice))
    if not linhas:
        return resposta(op, "O cliente não possui dívida ativa.")
    return resposta(op, f"<ArrayOfDividaAtiva>{linhas}</ArrayOfDividaAtiva>")


def _obter_divida_por_id(req: FakeRequest) -> FakeResponse:
    op = "ObterDividaAtiva"
    if _eh_vega(req):
        return resposta(op, NAO_ENCONTRADO_ID)
    id_virtual = inteiro(req.data, "idCliente")
    with closing(db()) as con:
        cliente, id_cedente = resolver(con, id_virtual)
        if cliente is None:
            return resposta(op, NAO_ENCONTRADO_ID)
        linhas = _dividas_do_credor(con, cliente, id_cedente, id_virtual)
    if not linhas:
        return resposta(op, "O cliente não possui dívida ativa.")
    return resposta(op, f"<ArrayOfDividaAtiva>{linhas}</ArrayOfDividaAtiva>")


def _consultar_cliente(req: FakeRequest) -> FakeResponse:
    op = "ConsultarCliente"
    with closing(db()) as con:
        cliente, _ = resolver(con, inteiro(req.data, "idCliente"))
    if cliente is None:
        return erro(op, NAO_ENCONTRADO_ID)
    n = cliente["ID_CLIENTE"]
    nascimento = date(1960 + n % 40, 1 + n % 12, 1 + n % 28)
    return resposta(
        op,
        f"<Cliente><IdCliente>{n}</IdCliente><Nome>{cliente['NOME']}</Nome>"
        f"<CpfCnpj>{cliente['CPF']}</CpfCnpj><DataNascimento>{data(nascimento)}</DataNascimento></Cliente>",
    )


def _contrato_detalhes(req: FakeRequest) -> FakeResponse:
    op = "ConsultarContratoDetalhes"
    with closing(db()) as con:
        contrato = con.execute(
            "SELECT * FROM DEMO_CONTRATOS WHERE ID_CONTRATO = ?", (inteiro(req.data, "idContrato"),)
        ).fetchone()
    if contrato is None:
        return erro(op, "Contrato não encontrado.")
    detalhes = {
        "PRODUTO": contrato["PRODUTO"],
        "NMPRODUTOCEDENTE": contrato["PRODUTO"],
        "IDT_20": "N",
    }
    corpo = "".join(
        f"<ContratoDetalhe><NomeDetalhe>{nome}</NomeDetalhe><Valor>{valor}</Valor></ContratoDetalhe>"
        for nome, valor in detalhes.items()
    )
    return resposta(op, f"<ArrayOfContratoDetalhe>{corpo}</ArrayOfContratoDetalhe>")


def _calcular_acordo(req: FakeRequest, operacao: str) -> FakeResponse:
    divida_xml = campo(req.data, "dividaXml")
    plano = max(inteiro(req.data, "plano", 1), 1)
    if plano > PLANO_MAXIMO:
        return erro(operacao, f"O plano máximo permitido é {PLANO_MAXIMO} parcelas.")
    with closing(db()) as con:
        total, id_contrato, id_cedente = total_das_dividas(con, divida_xml)
    if not id_contrato or total <= 0:
        return erro(operacao, "Nenhuma dívida foi informada para o cálculo.")

    try:
        primeira = date.fromisoformat(campo(req.data, "dataEntrada")[:10])
    except ValueError:
        primeira = date.today() + timedelta(days=6)
    try:
        entrada = float(campo(req.data, "valorEntradaDiferenciada", "0") or 0)
    except ValueError:
        entrada = 0.0

    if plano == 1:
        valores = [total]
    else:
        if not 0 < entrada < total:
            entrada = round(total * 0.20, 2)
        restante = round((total - entrada) / (plano - 1), 2)
        valores = [round(entrada, 2)] + [restante] * (plano - 1)

    parcelas = "".join(
        f"<ParcelaAcordo><Parcela>{i}</Parcela><ValorParcela>{valor}</ValorParcela>"
        f"<DataParcela>{data(primeira + timedelta(days=30 * (i - 1)))}</DataParcela></ParcelaAcordo>"
        for i, valor in enumerate(valores, start=1)
    )
    return resposta(
        operacao,
        "<Acordo>"
        f"<IdContrato>{id_contrato}</IdContrato><IdCedente>{id_cedente}</IdCedente>"
        f"<Plano>{plano}</Plano><ValorTotal>{round(sum(valores), 2)}</ValorTotal>"
        f"<ParcelasAcordo>{parcelas}</ParcelasAcordo></Acordo>",
    )


def _calcular_divida(req: FakeRequest) -> FakeResponse:
    divida_xml = campo(req.data, "dividaXml")
    if "<ArrayOfDividaAtiva>" not in divida_xml:
        divida_xml = f"<ArrayOfDividaAtiva>{divida_xml}</ArrayOfDividaAtiva>"
    return resposta("CalcularDivida", divida_xml)


def _plano_maximo(req: FakeRequest) -> FakeResponse:
    return resposta("ObterPlanoMaximoAcordo", f"<PlanoMaximo>{PLANO_MAXIMO}</PlanoMaximo>")


# ------------------------------------------------------------- despacho
_OPERACOES = {
    **collectsys_acordos.OPERACOES,
    "ObterDividaAtivaPorCPF": _obter_divida_por_cpf,
    "ObterDividaAtiva": _obter_divida_por_id,
    "ConsultarCliente": _consultar_cliente,
    "ConsultarContratoDetalhes": _contrato_detalhes,
    "CalcularAcordo": lambda req: _calcular_acordo(req, "CalcularAcordo"),
    "CalcularAcordoComDetalhe": lambda req: _calcular_acordo(req, "CalcularAcordoComDetalhe"),
    "CalcularDivida": _calcular_divida,
    "ObterPlanoMaximoAcordo": _plano_maximo,
}


@fake_http("POST", r"(?i)easycollectorWs\.asmx\?op=\w+")
def _soap(req: FakeRequest) -> FakeResponse:
    from ..errors import DemoNotCovered

    operacao = re.search(r"op=(\w+)", req.url).group(1)
    tratar = _OPERACOES.get(operacao)
    if tratar is None:
        raise DemoNotCovered(f"Operacao SOAP sem fake na demo: {operacao}")
    return tratar(req)
