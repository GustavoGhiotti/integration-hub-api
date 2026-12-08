# PROJETO — reescrever por projeto
"""Active Directory (ldap3): sem fake de dados na demo.

As rotas `/ad/*` abrem um socket LDAPS para o dominio. Na demo a guarda de rede bloqueia
esse socket (`DemoNetworkBlocked`) e o `app.py` responde 501 `indisponivel na demo`.
Fica registrado aqui, e nao silenciosamente, para quem procurar o fake do AD.
"""
