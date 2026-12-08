# Kit do modo demo

Camada que faz o projeto rodar sem SQL Server nem contas externas: o banco vira SQLite
(as queries T-SQL reais são traduzidas), as integrações viram fakes locais e uma guarda
de rede barra qualquer saída para a internet. Ligado por `DEMO_MODE=true` (ou `--demo`).

## KIT x PROJETO

Cada arquivo tem na primeira linha `# KIT — copiar como está` ou `# PROJETO — reescrever por projeto`.

| Arquivo | Tipo | Papel |
|---|---|---|
| `settings.py` | KIT | `is_demo()`, `demo_dir()`, raiz do projeto, `rota_sem_demo()` |
| `bootstrap.py` | KIT | `enable_demo()`: preenche o ambiente, semeia, instala guarda de rede e fakes HTTP |
| `sqlite_backend.py` | KIT | conexão SQLite que imita o subconjunto de `pyodbc` usado |
| `tsql.py` | KIT | tradutor T-SQL para SQLite |
| `handlers.py` | KIT | registro de handlers para o que o tradutor não cobre |
| `network_guard.py` | KIT | bloqueia sockets para fora (só loopback passa) |
| `http_fakes.py` | KIT | fakes de `requests` por método e URL |
| `outbox.py` | KIT | "caixa de saída": grava mensagens/e-mails em `runtime/demo/outbox/` |
| `errors.py` | KIT | exceções da demo |
| `projeto.py` | PROJETO | **toda** a configuração do projeto (bancos, rotas 501, variáveis de ambiente, pacote de fakes) |
| `seed.py` + `schema/` | PROJETO | tabelas e dados fictícios (`random.Random(42)`) |
| `fakes/` | PROJETO | handlers SQL, procedures e fakes HTTP das integrações do projeto |

## Convenção dos handlers

```python
@handler("sp_enviar_email")        # um único identificador = nome de procedure (EXEC [schema.]nome)
def _(conn, sql, params):          # conn: sqlite3.Connection
    return [{"id": 1}]             # list[dict] = result set; int = rowcount

@handler("FROM TB_X WHERE")        # texto com espaço = trecho do SQL (substring, sem EXEC)
```

Query sem tradução nem handler gera erro explícito listando a query (nunca silêncio); as rotas
sem fake respondem 501 "indisponível na demo".

## Portar para outro projeto

1. Copie `src/infrastructure/demo/` inteira (tipicamente `<backend>/src/infrastructure/demo/`).
2. Garanta a raiz do projeto: um `run.py` na raiz, ou um arquivo `.demo-root`, ou a variável `DEMO_ROOT`.
3. Reescreva `projeto.py`: `SCHEMAS_POR_BANCO`, `ROTAS_SEM_DEMO`, listas de variáveis de ambiente e `PACOTE_FAKES`.
4. Reescreva `schema/*.sql` (um arquivo por banco, só as tabelas/colunas que o código lê) e `seed.py`.
5. Troque no ponto de conexão existente: `if is_demo(): return connect_demo(banco)` (veja `sql_server_connection.py`).
6. Chame `enable_demo()` no entrypoint (`--demo`/`--reset-demo`) antes de importar o app.
7. Rode o projeto; cada erro "sem tradução/handler" pede um handler em `fakes/`. Cubra os fluxos principais com testes.
