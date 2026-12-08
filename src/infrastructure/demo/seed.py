# PROJETO — reescrever por projeto
"""Schema e seed ficticios do modo demo (somente stdlib).

`ensure_seeded()` cria um arquivo `<BANCO>.sqlite3` em `demo_dir()` para cada
`schema/<BANCO>.sql` e popula tudo com dados inventados (30 clientes, 60 dividas, 5 credores
fictícios, templates, filas, conversas, eventos de e-mail/SMS, auditoria).

- Os arquivos sao abertos direto com `sqlite3.connect(path)`: DDL numa conexao do
  `connect_demo` cairia no `:memory:` e se perderia.
- Nome do arquivo = nome do banco (`DB_CHATBOT`) ou do schema de 2 partes que as queries
  citam (`twilio`, `infobip`, `sinch`, `whatsapp`, `msg`, `APIAcme`): o `connect_demo` liga o
  arquivo com esse nome quando a query o cita.
- Marcador: tabela `__demo_meta` em DB_DESENVOLVIMENTO, escrita por ultimo. Sem marcador o
  seed recomeca do zero (uma execucao interrompida nunca deixa dados pela metade).
- Determinismo: `random.Random(42)`; datas relativas a hoje.
"""
import json
import random
import sqlite3
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

from .errors import DemoDatabaseError
from .settings import demo_dir

SCHEMA_DIR = Path(__file__).parent / "schema"
META_DB = "DB_DESENVOLVIMENTO"
SEMENTE = 42
VERSAO_SEED = "1"

USUARIO_DEMO = "operador.demo"
SENHA_DEMO = "demo123"
TOKEN_API_DEMO = "demo-token"
ROTAS_DEMO = "/acme,/digital,/upload,/ad,/emails,/gmail,/hvoice"

# (ID_CEDENTE, nome): ids reais do mapa de regras do hub, nomes inventados.
CREDORES = [(51, "Banco Alfa"), (81, "Banco Beta"), (4, "Banco Gama"), (65, "Banco Delta"), (71, "Banco Zeta")]
# O hub so emite PIX para o credor 3: este credor ficticio fecha o fluxo acordo -> boleto -> PIX.
CREDOR_PIX = (3, "Banco Eta")
TODOS_CREDORES = CREDORES + [CREDOR_PIX]
ID_CEDENTE_GERAL = 100  # "Grupo Acme": fallback dos numeros de envio

PRIMEIROS = [
    "Ana", "Bruno", "Carla", "Diego", "Elisa", "Fabio", "Gabriela", "Hugo", "Isabela", "Joao",
    "Karina", "Lucas", "Marina", "Nicolas", "Olivia", "Pedro", "Quiteria", "Rafael", "Sabrina",
    "Tiago", "Ursula", "Vitor", "Wanda", "Xavier", "Yara", "Zeca", "Aline", "Bernardo", "Camila", "Daniel",
]
SOBRENOMES = [
    "Almeida", "Barros", "Cardoso", "Duarte", "Esteves", "Ferraz", "Guedes", "Henriques",
    "Ibrahim", "Junqueira", "Klein", "Lacerda", "Moreira", "Nogueira", "Oliveira",
]
PRODUTOS = {
    51: ["Cartao de credito", "Emprestimo pessoal"],
    81: ["CARTAO PLATINUM", "EMPRESTIMO CONSIGNADO"],
    4: ["Cheque especial", "Financiamento de veiculo"],
    65: ["Credito direto", "Cartao de credito"],
    71: ["Emprestimo pessoal", "Credito rotativo"],
    3: ["Cartao de credito", "Credito pessoal"],
}
AGENTES = ["ana.souza", "bruno.lima", "carla.dias", "diego.melo"]
FILAS = ["Negociacao", "Boletos", "Suporte"]
FRASES_CLIENTE = [
    "Oi, recebi uma mensagem sobre minha divida.", "Quero saber o valor atualizado.",
    "Consigo parcelar em 6 vezes?", "Pode enviar o boleto por e-mail?", "Ja fiz o pagamento ontem.",
    "Qual a data limite para o desconto?", "Obrigado, vou pagar hoje.", "Prefiro pagar por PIX.",
]
FRASES_AGENTE = [
    "Ola! Aqui e da equipe de negociacao. Como posso ajudar?", "Seu saldo atualizado e de R$ 1.250,00.",
    "Sim, temos opcoes de 3 a 12 parcelas.", "Enviei o boleto para o seu e-mail.",
    "Confirmei o pagamento, obrigado!", "O desconto vale ate o fim da semana.",
    "Posso gerar o codigo PIX agora mesmo.", "Acordo formalizado com sucesso.",
]


def _stems():
    return sorted(p.stem for p in SCHEMA_DIR.glob("*.sql"))


def _arquivo(nome: str) -> Path:
    return demo_dir() / f"{nome}.sqlite3"


def _apagar_arquivos():
    for nome in _stems():
        for sufixo in ("", "-journal", "-wal", "-shm"):
            try:
                _arquivo(nome).with_name(_arquivo(nome).name + sufixo).unlink(missing_ok=True)
            except PermissionError as e:  # Windows: arquivo aberto por outro processo
                raise DemoDatabaseError(
                    "Nao foi possivel recriar os bancos demo: feche o servidor demo "
                    "que esta rodando e tente de novo."
                ) from e


def _criar_schemas():
    for nome in _stems():
        con = sqlite3.connect(_arquivo(nome))
        try:
            con.executescript((SCHEMA_DIR / f"{nome}.sql").read_text(encoding="utf-8"))
            con.commit()
        finally:
            con.close()


def _semeado() -> bool:
    caminho = _arquivo(META_DB)
    if not caminho.exists():
        return False
    con = sqlite3.connect(caminho)
    try:
        return con.execute("SELECT 1 FROM sqlite_master WHERE name = '__demo_meta'").fetchone() is not None
    finally:
        con.close()


def ensure_seeded(reset: bool = False) -> None:
    """Cria os bancos demo e semeia uma unica vez. `reset=True` apaga e recria tudo."""
    demo_dir().mkdir(parents=True, exist_ok=True)
    if reset or not _semeado():
        _apagar_arquivos()
        _criar_schemas()
        _popular(date.today())
    else:
        _criar_schemas()  # CREATE IF NOT EXISTS: so acrescenta tabelas novas


# ------------------------------------------------------------------ helpers
def _dt(valor: datetime) -> str:
    return valor.strftime("%Y-%m-%d %H:%M:%S")


def _hex(rng: random.Random, bits: int = 128) -> str:
    return f"{rng.getrandbits(bits):0{bits // 4}x}"


def _inserir(con: sqlite3.Connection, tabela: str, linhas: list):
    if not linhas:
        return
    colunas = list(linhas[0])
    nomes = ", ".join(f'"{c}"' for c in colunas)
    marcas = ", ".join("?" for _ in colunas)
    con.executemany(f"INSERT INTO {tabela} ({nomes}) VALUES ({marcas})", [tuple(l[c] for c in colunas) for l in linhas])


def _json(valor) -> str:
    return json.dumps(valor, ensure_ascii=False)


def _digito_cpf(base: str, peso: int) -> str:
    resto = sum(int(d) * p for d, p in zip(base, range(peso, 1, -1))) % 11
    return "0" if resto < 2 else str(11 - resto)


def _cpf(rng: random.Random) -> str:
    """CPF com digitos verificadores validos. Fictícios, gerados aleatoriamente; podem coincidir com um número real."""
    while True:
        base = "000" + "".join(str(rng.randrange(10)) for _ in range(6))
        d1 = _digito_cpf(base, 10)
        cpf = base + d1 + _digito_cpf(base + d1, 11)
        if len(set(cpf)) > 1:
            return cpf


def _telefone(rng: random.Random) -> str:
    return f"119000{rng.randrange(100000):05d}"


# --------------------------------------------------------------------- seed
def _popular(hoje: date):
    rng = random.Random(SEMENTE)
    agora = datetime.combine(hoje, datetime.min.time()).replace(hour=12)
    con = {nome: sqlite3.connect(_arquivo(nome)) for nome in _stems()}
    try:
        clientes = _clientes(rng)
        contratos = _contratos(rng, hoje, clientes)
        _collectsys(con["collectsys"], rng, hoje, clientes, contratos)
        _easycollector(con["easycollector"], rng, agora, clientes)
        _usuarios(con["APIAcme"], con["DB_API"], agora)
        _carteiras_e_numeros(con, rng)
        _templates(con, rng, agora)
        _envios(con["DB_CHATBOT"], rng, agora)
        _conversas(con["DB_CHATBOT"], con["DB_PORTALACORDO"], rng, agora, clientes)
        _sms(con["sinch"], con["infobip"], rng, agora, clientes)
        _emails(con["DB_EMAIL"], rng, agora, clientes)
        _auditoria(con["LOGS_ROBOS"], rng, agora)
        # Todos os outros bancos primeiro, o do marcador por ultimo: uma interrupcao nunca
        # deixa o marcador sem os dados. A tabela so nasce aqui (DDL nao abre transacao).
        for nome, c in con.items():
            if nome != META_DB:
                c.commit()
        con[META_DB].execute("CREATE TABLE __demo_meta (CHAVE TEXT PRIMARY KEY, VALOR TEXT NOT NULL)")
        _inserir(con[META_DB], "__demo_meta", [
            {"CHAVE": "versao", "VALOR": VERSAO_SEED},
            {"CHAVE": "semente", "VALOR": str(SEMENTE)},
            {"CHAVE": "criado_em", "VALOR": _dt(datetime.now())},
        ])
        con[META_DB].commit()
    finally:
        for c in con.values():
            c.close()


def _clientes(rng):
    clientes, cpfs = [], set()
    for i, primeiro in enumerate(PRIMEIROS):
        sobrenome = rng.choice(SOBRENOMES)
        cpf = _cpf(rng)
        while cpf in cpfs:
            cpf = _cpf(rng)
        cpfs.add(cpf)
        clientes.append({
            "ID_CLIENTE": 10000001 + i,
            "NOME": f"{primeiro} {sobrenome}",
            "CPF": cpf,
            "EMAIL": f"{primeiro}.{sobrenome}{i + 1:02d}@empresa.example".lower(),
            "TELEFONE": _telefone(rng),
        })
    return clientes


def _contratos(rng, hoje, clientes):
    contratos = []
    for i in range(60):
        id_cedente = CREDORES[i % 5][0]
        vencimento = hoje + timedelta(days=rng.randint(-90, 30))
        atraso = max(0, (hoje - vencimento).days)
        original = round(rng.uniform(300, 9000), 2)
        contratos.append({
            "ID_CONTRATO": 20000001 + i,
            "ID_CLIENTE": clientes[i // 2]["ID_CLIENTE"],
            "ID_CEDENTE": id_cedente,
            "NR_CONTRATO": f"{id_cedente:03d}{rng.randrange(10 ** 8):08d}",
            "PRODUTO": rng.choice(PRODUTOS[id_cedente]),
            "VL_ORIGINAL": original,
            "VL_ATUAL": round(original * (1 + 0.0033 * atraso), 2),
            "DT_VENCIMENTO": vencimento.isoformat(),
            "DIAS_ATRASO": atraso,
            "PARCELAS_ATRASO": atraso // 30 + (1 if atraso else 0),
            "STATUS": "ATIVO",
        })
    # Credor 3 (PIX): 6 contratos a mais, depois dos 60 (o resto do seed nao muda).
    for k in range(6):
        i = 60 + k
        vencimento = hoje + timedelta(days=rng.randint(-90, 30))
        atraso = max(0, (hoje - vencimento).days)
        original = round(rng.uniform(300, 9000), 2)
        contratos.append({
            "ID_CONTRATO": 20000001 + i,
            "ID_CLIENTE": clientes[k]["ID_CLIENTE"],
            "ID_CEDENTE": CREDOR_PIX[0],
            "NR_CONTRATO": f"{CREDOR_PIX[0]:03d}{rng.randrange(10 ** 8):08d}",
            "PRODUTO": rng.choice(PRODUTOS[CREDOR_PIX[0]]),
            "VL_ORIGINAL": original,
            "VL_ATUAL": round(original * (1 + 0.0033 * atraso), 2),
            "DT_VENCIMENTO": vencimento.isoformat(),
            "DIAS_ATRASO": atraso,
            "PARCELAS_ATRASO": atraso // 30 + (1 if atraso else 0),
            "STATUS": "ATIVO",
        })
    return contratos


def _collectsys(con, rng, hoje, clientes, contratos):
    _inserir(con, "DEMO_CREDORES", [
        {"ID_CEDENTE": i, "NOME": n, "NOME_FORMATADO": n} for i, n in TODOS_CREDORES
    ])
    _inserir(con, "DEMO_CLIENTES", clientes)
    _inserir(con, "DEMO_CONTRATOS", contratos)
    acordos, parcelas = [], []
    for k, contrato in enumerate(contratos[::7][:8]):
        n = rng.choice([3, 6, 12])
        total = round(contrato["VL_ATUAL"] * 0.7, 2)
        entrada = round(total * 0.2, 2)
        id_acordo = 30000001 + k
        acordos.append({
            "ID_ACORDO": id_acordo, "ID_CLIENTE": contrato["ID_CLIENTE"], "ID_CONTRATO": contrato["ID_CONTRATO"],
            "ID_CEDENTE": contrato["ID_CEDENTE"], "VL_ENTRADA": entrada, "QT_PARCELAS": n,
            "VL_TOTAL": total, "DT_ACORDO": (hoje - timedelta(days=rng.randint(1, 20))).isoformat(),
            "STATUS": "ATIVO",
        })
        resto = round((total - entrada) / (n - 1), 2)
        for nr in range(1, n + 1):
            vence = hoje + timedelta(days=30 * (nr - 1) + 5)
            digitos = "".join(str(rng.randrange(10)) for _ in range(47))
            parcelas.append({
                "ID_ACORDO": id_acordo, "NR_PARCELA": nr, "VALOR": entrada if nr == 1 else resto,
                "DT_VENCIMENTO": vence.isoformat(), "LINHA_DIGITAVEL": digitos,
                "PIX_COPIA_COLA": f"00020126DEMO{id_acordo}{nr:02d}5204000053039865802BR5909ACME DEMO6304{_hex(rng, 16)[:4].upper()}",
                "STATUS": "PAGA" if nr == 1 and k % 2 == 0 else "ABERTA",
            })
    _inserir(con, "DEMO_ACORDOS", acordos)
    _inserir(con, "DEMO_ACORDO_PARCELAS", parcelas)


def _easycollector(con, rng, agora, clientes):
    linhas = []
    for c in clientes:
        linhas.append({"ID_CLIENTE": c["ID_CLIENTE"], "TP_EMAIL": 0, "TP_ORIGEM": 0, "TP_HABILITADO": 1,
                       "NM_EMAIL": c["EMAIL"], "TP_PREFERENCIAL": 1, "DT_INCLUSAO": _dt(agora - timedelta(days=60))})
        if rng.random() < 0.3:
            linhas.append({"ID_CLIENTE": c["ID_CLIENTE"], "TP_EMAIL": 1, "TP_ORIGEM": 0, "TP_HABILITADO": 1,
                           "NM_EMAIL": c["EMAIL"].replace("@", ".alt@"), "TP_PREFERENCIAL": 0,
                           "DT_INCLUSAO": _dt(agora - timedelta(days=20))})
    _inserir(con, "TB_CLIENTE_EMAIL", linhas)


def _usuarios(api_acme, db_api, agora):
    registro = _dt(agora - timedelta(days=200))
    _inserir(api_acme, "TB_USUARIO", [
        {"ID": 2, "USERNAME": USUARIO_DEMO, "PASSWORD": SENHA_DEMO, "ROTAS_PERMITIDAS": ROTAS_DEMO,
         "PROVEDOR": "DEMO", "ATIVO": 1, "ID_USUARIO_COLLECTSYS": 1, "DT_REGISTRO": registro},
        {"ID": 4, "USERNAME": "parceiro.demo", "PASSWORD": SENHA_DEMO, "ROTAS_PERMITIDAS": "/acme",
         "PROVEDOR": "DEMO", "ATIVO": 1, "ID_USUARIO_COLLECTSYS": 2, "DT_REGISTRO": registro},
        {"ID": 5, "USERNAME": "inativo.demo", "PASSWORD": SENHA_DEMO, "ROTAS_PERMITIDAS": "/acme",
         "PROVEDOR": "DEMO", "ATIVO": 0, "ID_USUARIO_COLLECTSYS": 2, "DT_REGISTRO": registro},
    ])
    # ids 7..10 sao os usuarios por cedente do CollectSysCredentialsProvider
    _inserir(api_acme, "TB_USUARIO_COLLECTSYS", [
        {"ID": i, "USUARIO": f"demo.cobranca{i:02d}", "SENHA": SENHA_DEMO} for i in range(1, 11)
    ])
    _inserir(api_acme, "TB_LOGIN_MENSAGENS", [
        {"USERNAME": USUARIO_DEMO, "PASSWORD": SENHA_DEMO, "EMAIL": f"{USUARIO_DEMO}@empresa.example", "ATIVO": 1, "VEGA": 0},
        {"USERNAME": "supervisor.demo", "PASSWORD": SENHA_DEMO, "EMAIL": "supervisor.demo@empresa.example", "ATIVO": 1, "VEGA": 1},
    ])
    _inserir(api_acme, "TB_GOOGLE_CHAT", [
        {"NM_CHAT": "Alertas demo", "URL_CHAT_WEBHOOK": "http://localhost/demo-chat", "ATIVO": 1},
    ])
    _inserir(db_api, "TB_TOKEN_USUARIO", [
        {"USUARIO": USUARIO_DEMO, "SENHA": SENHA_DEMO, "TOKEN_KEY": TOKEN_API_DEMO},
    ])


def _carteiras_e_numeros(con, rng):
    todos = [(i, n) for i, n in TODOS_CREDORES] + [(ID_CEDENTE_GERAL, "Grupo Acme")]
    _inserir(con["msg"], "TB_CARTEIRA", [
        {"ID_CEDENTE": i, "NM_CEDENTE": n.upper(), "NM_CEDENTE_FORMATADO": n} for i, n in todos
    ])
    numeros = []
    for i, nome in todos:
        for canal in ("negociacao", "preventivo"):
            numeros.append({
                "NUMERO": f"55119000{rng.randrange(100000):05d}", "SERVICE_SID": f"MG{_hex(rng)}",
                "STATUS": "HIGH", "CEDENTE": nome, "ID_CEDENTE": i, "CANAL": canal,
            })
    _inserir(con["twilio"], "TB_NUMEROS", numeros)
    base = {"STATUS": "HIGH", "STATUS_REGISTRO": "ATIVADO", "STATUS_REMETENTE": "CONECTADO",
            "LIMITE_MENSAGENS_24H": 1000, "PROVEDOR": "INFOBIP", "ATIVO": 1, "NUMERO_VALIDO": 1, "CANAL": "WHATSAPP"}
    _inserir(con["infobip"], "TB_NUMEROS", [
        {**base, "NUMERO": f"55119000{rng.randrange(100000):05d}", "NOME_EXIBICAO": "Acme Atendimento",
         "CEDENTE": "GRUPO ACME", "ID_CEDENTE": ID_CEDENTE_GERAL, "CARTEIRAS_PERMITIDAS": None},
        {**base, "NUMERO": f"55119000{rng.randrange(100000):05d}", "NOME_EXIBICAO": "Banco Beta",
         "CEDENTE": "Banco Beta", "ID_CEDENTE": 81, "CARTEIRAS_PERMITIDAS": "81:Banco Beta"},
        {**base, "NUMERO": f"55119000{rng.randrange(100000):05d}", "NOME_EXIBICAO": "Numero em revisao",
         "CEDENTE": "Banco Gama", "ID_CEDENTE": 4, "CARTEIRAS_PERMITIDAS": None,
         "STATUS": "LOW", "STATUS_REMETENTE": "DESCONECTADO", "ATIVO": 0},
    ])


TEMPLATES = [
    ("cobranca_preventivo_v1", "Ola {{1}}, identificamos um valor em aberto com {{2}}. Responda para negociar.", 3),
    ("negociacao_proposta_v1", "{{1}}, temos uma proposta especial de {{2}} para quitar sua divida.", 3),
    ("acordo_confirmacao_v1", "Acordo confirmado, {{1}}! A primeira parcela de {{2}} vence em {{3}}.", 3),
    ("boleto_envio_v1", "{{1}}, segue o boleto do seu acordo. Valor: {{2}}.", 2),
    ("lembrete_vencimento_v1", "Lembrete: sua parcela de {{2}} vence em {{3}}, {{1}}.", 3),
]


def _templates(con, rng, agora):
    criado = _dt(agora - timedelta(days=45))
    twilio, infobip, meta = [], [], []
    for nome, corpo, n_vars in TEMPLATES:
        variaveis = {str(i): ["nome", "valor", "data"][i - 1] for i in range(1, n_vars + 1)}
        twilio.append({
            "SID_TEMPLATE": f"HX{_hex(rng)}", "NOME_TEMPLATE": nome, "LINGUA": "pt_BR", "CRIADO_EM": criado,
            "VARIAVEIS": _json(variaveis), "TIPOS": _json(["twilio/text"]), "CORPOS": _json({"twilio/text": corpo}),
            "ACOES": _json({}), "MEDIA": _json({}), "TITULOS": _json({}), "SUBTITULOS": _json({}),
            "STATUS_APROVACAO": "Aprovado", "MOTIVO_REJEICAO": None, "DATA_APROVACAO": criado,
        })
        infobip.append({
            "SID_TEMPLATE": nome, "NOME_TEMPLATE": nome, "LINGUA": "pt_BR",
            "VARIAVEIS": _json({"body": [str(i) for i in range(1, n_vars + 1)]}), "TIPOS": _json(["body"]),
            "CORPOS": _json({"body": corpo}), "ACOES": _json({}), "MEDIA": _json({}),
            "TITULOS": _json({}), "SUBTITULOS": _json({}),
            "STATUS_APROVACAO": "APPROVED", "MOTIVO_REJEICAO": None, "DATA_APROVACAO": criado,
        })
    _inserir(con["twilio"], "TB_TEMPLATES", twilio)
    _inserir(con["infobip"], "TB_TEMPLATES", infobip)

    # (status, ativo, qualidade, evento)
    situacoes = [
        ("APROVADO", 1, "GREEN", "TEMPLATE_APROVADO"), ("APROVADO", 1, "GREEN", "TEMPLATE_APROVADO"),
        ("APROVADO", 1, "YELLOW", "QUALITY_ATUALIZADA"), ("APROVADO", 1, "GREEN", "TEMPLATE_APROVADO"),
        ("APROVADO", 0, "GREEN", "TEMPLATE_DESATIVADO"), ("RASCUNHO", 1, None, "TEMPLATE_CRIADO"),
        ("EM_REVISAO", 1, None, "TEMPLATE_SUBMETIDO"), ("DELETADO", 0, None, "TEMPLATE_DELETADO"),
    ]
    eventos = []
    for i, (status, ativo, qualidade, evento) in enumerate(situacoes):
        nome, corpo, n_vars = TEMPLATES[i % len(TEMPLATES)]
        nome_meta = f"{nome}_meta{i + 1}"
        criado_i = agora - timedelta(days=40 - i * 3)
        meta.append({
            "NOME_INTERNO": f"{nome.replace('_', ' ').title()} #{i + 1}", "NOME_TEMPLATE_META": nome_meta,
            "IDIOMA": "pt_BR", "CATEGORIA_META": "UTILITY" if i % 2 == 0 else "MARKETING",
            "STATUS_TEMPLATE": status, "QUALITY_STATUS": qualidade, "ATIVO": ativo,
            "HEADER_TIPO": "TEXT" if i % 3 == 0 else None, "HEADER_TEXTO": "Acme Cobranca" if i % 3 == 0 else None,
            "BODY_TEXTO": corpo, "FOOTER_TEXTO": "Responda SAIR para nao receber mais.",
            "BUTTONS_JSON": _json([{"type": "QUICK_REPLY", "text": "Quero negociar"}]),
            "COMPONENTES_JSON": _json([{"type": "BODY", "text": corpo}]),
            "VARIAVEIS_JSON": _json([f"var{k}" for k in range(1, n_vars + 1)]),
            "ID_TEMPLATE_META": f"{rng.randrange(10 ** 15, 10 ** 16)}" if status in ("APROVADO", "DELETADO") else None,
            "ULTIMO_EVENTO_META": evento, "ULTIMO_PAYLOAD_META": _json({"event": evento}),
            "CRIADO_POR": USUARIO_DEMO, "ORIGEM_CADASTRO": "ATLAS", "DATA_CRIACAO": _dt(criado_i),
            "DATA_ATUALIZACAO": _dt(criado_i + timedelta(days=2)),
            "DATA_ULTIMA_SINCRONIA": _dt(criado_i + timedelta(days=2)) if status != "RASCUNHO" else None,
        })
        eventos.append({
            "ID_TEMPLATE": i + 1, "TIPO_EVENTO": "TEMPLATE_CRIADO", "STATUS_ANTERIOR": None, "STATUS_NOVO": "RASCUNHO",
            "QUALITY_ANTERIOR": None, "QUALITY_NOVO": None, "ORIGEM_EVENTO": "ATLAS",
            "DESCRICAO_EVENTO": "Template criado no Atlas", "PAYLOAD_EVENTO": _json({}),
            "USUARIO_RESPONSAVEL": USUARIO_DEMO, "DATA_EVENTO": _dt(criado_i),
        })
        if status != "RASCUNHO":
            eventos.append({
                "ID_TEMPLATE": i + 1, "TIPO_EVENTO": evento, "STATUS_ANTERIOR": "EM_REVISAO", "STATUS_NOVO": status,
                "QUALITY_ANTERIOR": None, "QUALITY_NOVO": qualidade, "ORIGEM_EVENTO": "META_WEBHOOK",
                "DESCRICAO_EVENTO": f"Evento {evento} recebido da Meta", "PAYLOAD_EVENTO": _json({"event": evento}),
                "USUARIO_RESPONSAVEL": None, "DATA_EVENTO": _dt(criado_i + timedelta(days=2)),
            })
    _inserir(con["whatsapp"], "TB_WHATSAPP_TEMPLATES", meta)
    _inserir(con["whatsapp"], "TB_WHATSAPP_TEMPLATE_EVENTOS", eventos)


def _envios(con, rng, agora):
    linhas = []
    for k in range(20):
        quando = agora - timedelta(days=k % 2, minutes=k * 7)
        provedor = "TWILIO" if k % 2 == 0 else "INFOBIP"
        id_cedente = CREDORES[k % 5][0]
        linhas.append({
            "PROVEDOR": provedor, "NUMERO": f"55119000{k % 4:05d}", "DATA_REFERENCIA": quando.date().isoformat(),
            "QTD_ENVIOS": 1, "DT_ATUALIZACAO": _dt(quando), "NUMERO_DESTINO": f"55119000{rng.randrange(100000):05d}",
            "ID_CEDENTE": id_cedente, "ID_CEDENTE_NORMALIZADO": id_cedente,
            "CANAL": "negociacao" if k % 3 else "preventivo", "ID_USUARIO_SOLICITANTE": 2,
            "USUARIO_SOLICITANTE": USUARIO_DEMO, "TEMPLATE": TEMPLATES[k % 5][0], "MESSAGE_ID": f"SM{_hex(rng)}",
        })
    _inserir(con, "TB_CONTROLE_ENVIOS_NUMERO", linhas)


def _conversas(chatbot, portal, rng, agora, clientes):
    def mensagens_whatsapp(tabela, n_conversas, escolhidos):
        linhas = []
        for c in escolhidos[:n_conversas]:
            sid = f"CH{_hex(rng)}"
            dia = agora - timedelta(days=rng.randint(0, 6))
            origem = f"55119000{rng.randrange(100000):05d}"
            destino = f"55{c['TELEFONE']}"
            for j in range(6):
                cliente = j % 2 == 1
                linhas.append({
                    "ID_MENSAGEM": f"IM{_hex(rng, 64)}", "ID_CONVERSA": sid, "CPF": c["CPF"],
                    "NUMERO_ORIGEM": destino if cliente else origem, "NUMERO_DESTINO": origem if cliente else destino,
                    "DATA_ENVIO": _dt(dia + timedelta(minutes=3 * j)), "DIRECAO": "CLIENTE" if cliente else "AGENTE",
                    "CLIENTE": 1 if cliente else 0,
                    "MENSAGEM": rng.choice(FRASES_CLIENTE if cliente else FRASES_AGENTE), "MIDIA": None,
                })
        _inserir(chatbot, tabela, linhas)

    mensagens_whatsapp("TB_MENSAGENS", 8, clientes)
    mensagens_whatsapp("TB_MENSAGENS_VEGA", 3, clientes[10:])

    linhas = []
    for k in range(10):
        sid = f"CH{_hex(rng)}"
        fila = FILAS[k % 3]
        agente = AGENTES[k % len(AGENTES)]
        visitante = f"web_{_hex(rng, 32)}"
        dia = agora - timedelta(days=rng.randint(0, 6))
        for j in range(6):
            cliente = j % 2 == 1
            linhas.append({
                "ID_MENSAGEM": f"IM{_hex(rng, 64)}", "CONVERSATION_SID": sid, "FILA": fila,
                "IDENTIFY": visitante if cliente else agente, "DIRECAO": "CLIENTE" if cliente else "AGENTE",
                "CLIENTE": 1 if cliente else 0, "MENSAGEM": rng.choice(FRASES_CLIENTE if cliente else FRASES_AGENTE),
                "MIDIA": None, "DT_CRIACAO": _dt(dia + timedelta(minutes=2 * j)),
            })
    _inserir(portal, "TB_CHAT_MENSAGENS", linhas)


def _sms(sinch, infobip, rng, agora, clientes):
    status = [(1, "enviado"), (2, "entregue"), (3, "falha")]
    linhas = []
    for k in range(25):
        c = clientes[k % len(clientes)]
        codigo, texto = status[(0, 1, 1, 1, 2)[k % 5]]
        quando = agora - timedelta(days=k % 7, minutes=k)
        linhas.append({
            "CAMPANHA": f"campanha-demo-{k % 3 + 1}", "NUMERO_DESTINATARIO": c["TELEFONE"],
            "CONTEUDO_SMS": f"{c['NOME'].split()[0]}, voce tem uma oferta de acordo. Acesse o portal.",
            "DATA_ENVIO": _dt(quando), "STATUS_ENVIO": codigo, "DETALHE_STATUS": texto,
            "MESSAGE_ID": f"sms-{_hex(rng, 64)}", "DATA_ATUALIZACAO": _dt(quando + timedelta(minutes=1)),
            "RESPOSTA_CLIENTE": "SAIR" if k % 9 == 0 else None,
            "DATA_RESPOSTA": _dt(quando + timedelta(minutes=5)) if k % 9 == 0 else None,
        })
    _inserir(sinch, "TB_REGISTRO_SMS", linhas)
    _inserir(sinch, "TB_REGISTRO_SMS_RAW", [
        {"HEADERS": _json({"content-type": "application/json"}), "BODY": _json({"event": "DELIVERED", "id": f"sms-{k}"}),
         "DATA_RECEBIMENTO": _dt(agora - timedelta(hours=k))} for k in range(5)
    ])
    eventos = []
    for k in range(20):
        c = clientes[(k * 3) % len(clientes)]
        quando = agora - timedelta(hours=k * 5)
        entregue = k % 6 != 0
        eventos.append({
            "ID_MENSAGEM": f"inf-{_hex(rng, 64)}", "TO": c["TELEFONE"], "DT_ENVIO": _dt(quando),
            "DT_ENTREGA": _dt(quando + timedelta(seconds=8)) if entregue else None,
            "STATUS": "DELIVERED" if entregue else "UNDELIVERABLE",
            "STATUS_DESC": "Message delivered to handset" if entregue else "Number not reachable",
            "VALOR": 0.075, "ERRO": None if entregue else "EC_ABSENT_SUBSCRIBER",
            "RAW_JSON": _json({"to": c["TELEFONE"]}), "DT_REGISTRO": _dt(quando + timedelta(seconds=9)),
        })
    _inserir(infobip, "TB_WEBHOOK", eventos)


def _emails(con, rng, agora, clientes):
    raw, eventos, resumo = [], [], []
    for k in range(12):
        c = clientes[k * 2]
        message_id = f"msg-{_hex(rng, 64)}"
        template_id = f"d-{_hex(rng, 64)}"
        id_cedente = str(CREDORES[k % 5][0])
        base = agora - timedelta(days=k % 6, hours=k)
        sequencia = [("processed", 0), ("delivered", 1)]
        sorteio = rng.random()
        if sorteio < 0.15:
            sequencia = [("processed", 0), ("bounce", 1)]
        elif sorteio < 0.25:
            sequencia = [("dropped", 0)]
        else:
            if rng.random() < 0.6:
                sequencia.append(("open", 30))
            if rng.random() < 0.3:
                sequencia.append(("click", 40))
        agg = {"EMAIL": c["EMAIL"], "MESSAGE_ID": message_id, "TEMPLATE_ID": template_id, "ID_CEDENTE": id_cedente,
               "FOI_ENVIADO": 0, "FOI_ENTREGUE": 0, "FOI_ADIADO": 0, "FOI_ABERTO": 0, "FOI_CLICADO": 0,
               "FOI_BOUNCE": 0, "FOI_BLOQUEADO": 0, "FOI_DROPADO": 0, "FOI_SPAM": 0, "EMAIL_INVALIDO": 0,
               "QTD_ABERTURAS": 0, "QTD_CLIQUES": 0, "DATA_ATUALIZACAO": _dt(base)}
        for evento, minutos in sequencia:
            quando = _dt(base + timedelta(minutes=minutos))
            id_raw = len(raw) + 1
            sg_id = f"sg-{_hex(rng, 64)}"
            corpo = {"email": c["EMAIL"], "event": evento, "sg_event_id": sg_id, "sg_message_id": message_id}
            raw.append({"HEADERS": _json({"user-agent": "SendGrid Event API"}), "BODY": _json(corpo), "PROCESSADO": 1,
                        "TENTATIVAS": 1, "DATA_RECEBIMENTO": quando, "DATA_PROCESSAMENTO": quando, "ERRO": None})
            motivo = "550 mailbox unavailable" if evento in ("bounce", "dropped") else None
            eventos.append({
                "SG_EVENT_ID": sg_id, "EVENTO": evento, "CATEGORIA": "cobranca", "EMAIL": c["EMAIL"],
                "MESSAGE_ID": message_id, "TEMPLATE_ID": template_id, "DATA_EVENTO": quando, "MOTIVO": motivo,
                "STATUS_SMTP": "5.1.1" if motivo else "2.0.0", "TIPO_BOUNCE": "bounce" if evento == "bounce" else None,
                "URL": "https://portal.empresa.example/acordo" if evento == "click" else None,
                "USER_AGENT": "Mozilla/5.0 (Demo)" if evento in ("open", "click") else None,
                "IP": "198.51.100.7", "RAW_ID": id_raw, "ID_CEDENTE": id_cedente, "AGREGADO": 1,
            })
            if evento in ("processed", "delivered"):
                agg["FOI_ENVIADO"] = 1
                agg["DATA_ULTIMO_ENVIO" if evento == "processed" else "DATA_ULTIMA_ENTREGA"] = quando
            if evento == "delivered":
                agg["FOI_ENTREGUE"] = 1
            if evento == "open":
                agg.update(FOI_ABERTO=1, QTD_ABERTURAS=1, DATA_PRIMEIRA_ABERTURA=quando, DATA_ULTIMA_ABERTURA=quando)
            if evento == "click":
                agg.update(FOI_CLICADO=1, QTD_CLIQUES=1, DATA_PRIMEIRO_CLIQUE=quando, DATA_ULTIMO_CLIQUE=quando)
            if evento in ("bounce", "dropped"):
                agg.update(EMAIL_INVALIDO=1, DATA_ULTIMA_FALHA=quando, MOTIVO_FALHA=motivo)
                agg["FOI_BOUNCE" if evento == "bounce" else "FOI_DROPADO"] = 1
        resumo.append(agg)
    for linha in resumo:  # mesmas colunas em todas as linhas
        for coluna in ("DATA_ULTIMO_ENVIO", "DATA_ULTIMA_ENTREGA", "DATA_PRIMEIRA_ABERTURA", "DATA_ULTIMA_ABERTURA",
                       "DATA_PRIMEIRO_CLIQUE", "DATA_ULTIMO_CLIQUE", "DATA_ULTIMA_FALHA", "MOTIVO_FALHA"):
            linha.setdefault(coluna, None)
    _inserir(con, "MONITOR_SENDGRID_RAW", raw)
    _inserir(con, "MONITOR_SENDGRID_EVENTOS", eventos)
    _inserir(con, "MONITOR_SENDGRID", resumo)


ROTAS_AUDITORIA = [
    ("GET", "/auth/token", "AUTENTICACAO"), ("GET", "/acme/obter-dividas-ativa", "NEGOCIACAO"),
    ("GET", "/acme/propostas-parcelado", "NEGOCIACAO"), ("POST", "/acme/proposta-divida", "NEGOCIACAO"),
    ("POST", "/acme/formalizar", "FORMALIZACAO"), ("POST", "/acme/emitir-boleto", "BOLETO"),
    ("POST", "/digital/twilio/envio-mensagens-whatsapp", "WHATSAPP"),
]


def _auditoria(con, rng, agora):
    execucoes, etapas = [], []
    for k in range(25):
        metodo, rota, fluxo = ROTAS_AUDITORIA[k % len(ROTAS_AUDITORIA)]
        inicio = agora - timedelta(hours=k * 3)
        duracao = rng.randint(80, 1800)
        status = 200 if k % 8 else 500
        id_execucao = str(uuid.UUID(int=rng.getrandbits(128)))
        cliente = 10000001 + k % 30
        execucoes.append({
            "ID_EXECUCAO": id_execucao, "REQUEST_ID": _hex(rng, 64), "CORRELATION_ID": _hex(rng, 64),
            "DT_INICIO_UTC": _dt(inicio), "DT_FIM_UTC": _dt(inicio + timedelta(milliseconds=duracao)),
            "DURACAO_MS": duracao, "METODO_HTTP": metodo, "ROTA": rota, "ENDPOINT": rota, "FLUXO": fluxo,
            "ID_CLIENTE": str(cliente), "ID_CEDENTE": str(CREDORES[k % 5][0]), "NOME_CEDENTE": CREDORES[k % 5][1],
            "ID_USUARIO": 2, "USUARIO": USUARIO_DEMO, "TIPO_AUTENTICACAO": "JWT", "IP_CLIENTE": "127.0.0.1",
            "ORIGEM_CHAMADA": "DEMO", "AMBIENTE": "DEMO", "NOME_APLICACAO": "integration-hub-api",
            "SUCESSO": 1 if status == 200 else 0, "STATUS_PROCESSO": "CONCLUIDO" if status == 200 else "ERRO",
            "STATUS_HTTP": status, "TIPO_EXCECAO": None if status == 200 else "CollectSysException",
            "MENSAGEM_ERRO": None if status == 200 else "Falha simulada no sistema de cobranca",
        })
        if rota.startswith("/acme"):
            etapas.append({
                "ID_EXECUCAO": id_execucao, "ORDEM": 1, "TENTATIVA": 1, "TIPO_ETAPA": "INTEGRACAO",
                "PROVEDOR": "COLLECTSYS", "OPERACAO": "ObterDividas", "METODO_HTTP": "POST",
                "ID_CLIENTE": str(cliente), "DT_INICIO_UTC": _dt(inicio), "DURACAO_MS": duracao // 2,
                "SUCESSO": 1 if status == 200 else 0, "STATUS_HTTP_EXTERNO": status,
            })
    _inserir(con, "TB_API_EXECUCAO", execucoes)
    _inserir(con, "TB_API_ETAPA", etapas)
