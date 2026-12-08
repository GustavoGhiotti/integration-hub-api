-- PROJETO — reescrever por projeto
-- DB_API: token legado (rotas protegidas por @token_require_api). No SQL Server os campos
-- sao criptografados (DECRYPTBYKEY); no demo ficam em texto puro e a query exige handler.
CREATE TABLE IF NOT EXISTS TB_TOKEN_USUARIO (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    USUARIO TEXT NOT NULL,
    SENHA TEXT NOT NULL,
    TOKEN_KEY TEXT NOT NULL
);
