-- PROJETO — reescrever por projeto
-- DB_DESENVOLVIMENTO: tabelas sem schema. As do schema APIAcme estao em APIAcme.sql.
-- Tambem guarda __demo_meta (marcador de que o seed rodou), criada pelo seed.py.
CREATE TABLE IF NOT EXISTS TB_RECUPERACAO_SENHA (
    ID INTEGER PRIMARY KEY AUTOINCREMENT,
    USUARIO_ID INTEGER NOT NULL,
    TOKEN_HASH TEXT NOT NULL,
    EXPIRA_EM TEXT NOT NULL,
    USADO INTEGER NOT NULL DEFAULT 0
);
