# PROJETO — reescrever por projeto
"""Configuracao especifica do integration-hub-api. Os modulos do kit (settings, bootstrap,
sqlite_backend) leem tudo o que e do projeto daqui; ao portar o kit, so este arquivo muda."""

# Pacote Python dos fakes das integracoes (importado em `enable_demo` para registrar handlers).
PACOTE_FAKES = "src.infrastructure.demo.fakes"

# Rotas secundarias sem fake no demo (AD, voz, automacao do easycollector, Gmail):
# respondem 501 `indisponivel na demo` em vez de tentar a integracao.
ROTAS_SEM_DEMO = ("/ad/", "/hvoice/", "/easycollector/status", "/gmail/")

# Em producao os schemas de 2 partes (`twilio.T`) vivem DENTRO do banco SQL Server de cada
# conexao. Na demo cada schema e um arquivo SQLite, ligado (ATTACH) ja na conexao; o SQLite
# aceita no maximo 10 ATTACH por conexao.
SCHEMAS_POR_BANCO = {
    "DB_CHATBOT": ("twilio", "infobip", "msg", "sinch", "whatsapp"),
    "DB_DESENVOLVIMENTO": ("APIAcme",),
    "DB_SMS": ("infobip",),
}

# Variaveis de ambiente que o app le; so preenchidas se estiverem vazias.
FIXOS = {"DB_USER": "demo", "DB_PASSWORD": "demo"}
SERVIDORES = ("DB_71", "DB_72", "DB_66", "DB_65", "DB_248", "DB_170")
URLS = {
    "SENDGRID_BASE_URL": "sendgrid",
    "INFOBIP_BASE_URL": "infobip",
    "VCOM_BASE_URL": "vcom",
    "COPILOT_META_WEBHOOK_URL": "copilot",
}
SEGREDOS = ("TOKEN_DB_API", "TOKEN_KEY", "SENDGRID_API_KEY", "INFOBIP_API_KEY", "AUTH_TOKEN",
            "META_VERIFY_TOKEN", "META_APP_SECRET", "API_SISTEMA_ACME_INTERNAL_TOKEN",
            "BOLETO_FILENAME_KEY", "COPILOT_META_WEBHOOK_TOKEN", "WHATSAPP_META_ACCESS_TOKEN", "SMTP_PASSWORD")
SEGREDOS_LONGOS = ("JWT_SECRET",)  # 32 bytes (chave HS256)
# nome -> (prefixo, bytes aleatorios em hex): o cliente da Twilio exige o SID preenchido.
IDS_ALEATORIOS = {"ACCOUNT_SID": ("AC", 16), "WHATSAPP_META_WABA_ID": ("", 8)}
# Valores fixos (nao secretos) que os clientes das integracoes exigem preenchidos.
CONFIG = {
    "INFOBIP_AUTH_TYPE": "App",
    "INFOBIP_WHATSAPP_ENDPOINT": "/whatsapp/1/message/template",
    "BETA_BOLETO_EMAIL": "boletos@empresa.example",  # o boleto Beta le o PDF por IMAP: 501 na demo
    "SMTP_HOST": "smtp.exemplo.invalid",
    "SMTP_PORT": "587",
    "SMTP_USER": "boletos@empresa.example",
    "SMTP_FROM": "boletos@empresa.example",
}
# Processos auxiliares desligados na demo (Telegram, scheduler, autostart de bots).
DESLIGAR = ("BOT_AUTOSTART", "ENABLE_TELEGRAM_BOT", "ENABLE_TEMPLATE_SCHEDULER")
