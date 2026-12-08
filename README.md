# Integration Hub API

> **Versão de portfólio.** Código real de produção, anonimizado: nomes de empresa, clientes, pessoas, hosts, e-mails e credenciais foram trocados por valores fictícios (`Acme`, `Banco Alfa`, `10.0.0.x`, `empresa.example`). Toda configuração sensível vem do `.env` (modelo em `.env.example`). O código não aponta para nenhum sistema real.

API central (Flask) que integra os sistemas de uma operação de cobrança: consulta e negociação de dívidas no sistema de cobrança (SOAP), emissão de boletos e PIX, envio de SMS, e-mail (SendGrid/Gmail), WhatsApp (Meta e Twilio), RCS (Infobip), áudios de ligações e autenticação via Active Directory. Inclui um consumidor de webhooks do SendGrid em processo dedicado, um bot de Telegram para consultas operacionais e um painel React para upload de arquivos.

**Stack:** Python, Flask (blueprints), Waitress, pyodbc/SQL Server, requests/SOAP, React + Vite + TypeScript + Tailwind

## Rodar a demo

A demo roda tudo local, com dados fictícios, sem `.env`, sem SQL Server e sem nenhuma conta externa. Nada sai da sua máquina (exceto o Swagger UI em `/docs`, que o navegador carrega de CDN): o banco é um SQLite local, as integrações (cobrança SOAP, Twilio, Infobip, Meta, SMTP) são simuladas e o servidor escuta só em `127.0.0.1`.

**Requisitos:** Python 3.11+ e Node 20.19+ ou 22.12+ (o Node só é preciso para o painel React).

Na pasta `integration-hub-api/`, crie e ative o ambiente virtual (um bloco por sistema):

```bash
# Linux / macOS
python3 -m venv .venv && source .venv/bin/activate

# Git Bash (Windows)
python -m venv .venv && source .venv/Scripts/activate
```

```powershell
# Windows PowerShell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
```

```bat
:: Windows cmd
py -3.12 -m venv .venv
.venv\Scripts\activate.bat
```

Depois, em qualquer sistema:

```bash
# 1. API
pip install -r requirements.txt
python run.py --demo              # http://127.0.0.1:8030  (--port N muda a porta, --reset-demo recria os dados)

# 2. Frontend, em outro terminal (opcional)
cd frontend
npm install
npm run dev                       # faz proxy de /api para a API; a URL vem de VITE_API_URL (veja frontend/.env.example)
```

`npm run build` gera `frontend/dist`, que a própria API serve em `http://127.0.0.1:8030/`.

**Usuário da demo:** `operador.demo` / `demo123` (Basic auth em `GET /auth/token`; o token volta em `token` e vai no `Authorization: Bearer ...`). O login do painel React aceita o mesmo usuário e senha.

**O que experimentar** (documentação interativa em `/docs`):

1. `GET /auth/token` com o usuário da demo.
2. `GET /acme/obter-dividas-ativa` com o header `cpfCnpj: 00010433236` lista as dívidas por credor.
3. Acordo: propostas de parcelamento, formalizar o acordo, emitir boleto e linha digitável.
4. PIX: use o **Banco Eta** (`idCedente` 3). Pela regra real de produção só ele tem PIX; os outros credores respondem "Codigo PIX indisponivel".
5. WhatsApp (Twilio/Infobip): o envio vira um arquivo em `runtime/demo/outbox/`.
6. Webhooks (Infobip, Sinch, Meta): chame os endpoints e veja o registro no banco da demo.

**Exemplo completo (curl, Linux/macOS/Git Bash).** Com a API no ar e os dados recém-criados (`python run.py --demo --reset-demo`), este é o caminho de um cliente do Banco Eta (o CPF `00010433236` é fixo, porque o seed é determinístico). As datas variam com o dia em que você roda; o `idAcordo` volta no `formalizar`.

```bash
B=http://127.0.0.1:8030

# 1. token (o campo "token" vai no Authorization: Bearer)
TOKEN=$(curl -s -u operador.demo:demo123 $B/auth/token | python3 -c "import sys,json;print(json.load(sys.stdin)['token'])")
H="Authorization: Bearer $TOKEN"

# 2. dívidas do cliente (o Banco Eta é o idCedente 3; idCliente 110000001, contrato 20000061)
curl -s $B/acme/obter-dividas-ativa -H "$H" -H "cpfCnpj: 00010433236"

# 3. propostas de parcelamento
curl -s $B/acme/propostas-parcelado -H "$H" -H "idCliente: 110000001" -H "idContrato: 20000061"

# 4. simular e 5. formalizar o acordo em 3 parcelas (entrada 1291.51, vencimento em 7 dias)
DATA=$(python3 -c "import datetime;print(datetime.date.today()+datetime.timedelta(days=7))")
PEDIDO='{"idCliente":110000001,"idContrato":20000061,"valorEntrada":1291.51,"parcelamento":3,"dataPagamento":"'$DATA'"}'
curl -s -X POST $B/acme/proposta-divida -H "$H" -H "Content-Type: application/json" -d "$PEDIDO"
curl -s -X POST $B/acme/formalizar      -H "$H" -H "Content-Type: application/json" -d "$PEDIDO"   # devolve "idAcordo": 30000009

# 6. boleto e 7. PIX do acordo (troque 30000009 pelo idAcordo devolvido)
curl -s -X POST $B/acme/emitir-boleto -H "$H" -H "Content-Type: application/json" \
     -d '{"idCliente":110000001,"idAcordo":30000009,"parcela":1,"idCedente":3}'
curl -s -X POST $B/acme/emitir-pix -H "$H" -H "Content-Type: application/json" \
     -d '{"cedente":"Banco Eta","idCliente":110000001,"idAcordo":30000009,"idCedente":3}'
```

O fluxo completo, para todos os credores e com asserções, está em `tests/demo/test_fluxos_principais.py`.

**Onde ficam os artefatos:** tudo em `runtime/demo/` (ignorado pelo git): bancos SQLite, `outbox/<canal>/` (mensagens e e-mails "enviados") e `uploads/` (arquivos enviados). `--reset-demo` apaga e recria os dados.

**O que responde 501** (`{"erro": "indisponível na demo"}`): rotas sem simulação, como `/ad/`, `/hvoice/`, `/gmail/`, `/easycollector/status`, o boleto do Banco Beta (lê o PDF por IMAP) e as consultas tabulares.

**Testes:** `pip install -r requirements-dev.txt` e `python -m pytest tests`. A varredura de rotas é `python tools/route_sweep.py`.

## Destaques

- Arquitetura em camadas: `presentation` (controllers/schemas) → `application` (services/use cases) → `domain` (entidades, estratégias por carteira) → `infrastructure` (repositórios SQL, clientes externos).
- Strategy pattern para regras de parcelamento e regras por cedente (`domain/strategies`, `cedente_rules`).
- Auditoria de requisições com spool local e flush assíncrono para o banco.
- Consumidor de webhooks em processo único (`run_consumer.py`) para evitar concorrência entre workers da API.

## Estrutura

```text
integration-hub-api/
├── arquivos/
│   └── qrcode/
├── documentacao/
│   ├── gmail services/
│   └── negociacao/
├── frontend/
│   └── src/
│       ├── components/
│       ├── lib/
│       └── pages/
├── src/
│   ├── application/
│   │   ├── gateways/
│   │   ├── services/
│   │   └── use_cases/
│   ├── domain/
│   │   ├── dtos/
│   │   ├── entities/
│   │   ├── enums/
│   │   ├── exceptions/
│   │   ├── repositories/
│   │   ├── strategies/
│   │   └── utils/
│   ├── infrastructure/
│   │   ├── database/
│   │   ├── external/
│   │   ├── logging/
│   │   ├── queue/
│   │   ├── repositories/
│   │   ├── security/
│   │   └── servers/
│   ├── presentation/
│   │   ├── controllers/
│   │   ├── error/
│   │   └── schemas/
│   ├── shared/
│   │   └── utils/
│   └── static/
├── app.py
├── requirements.txt
├── run.py
├── run_bot.py
└── run_consumer.py
```

## Como executar

```bash
pip install -r requirements.txt
cp .env.example .env   # ajuste os valores
python run.py            # API
python run_consumer.py   # consumidor de webhooks
python run_bot.py        # bot de Telegram
```
