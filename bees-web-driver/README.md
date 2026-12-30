# BEES Web Driver

Lê as rotas do dia no portal BEES Deliver e manda para a aba **Monitoramento** da central.
Só leitura: não altera nada no BEES. Roda ao lado da fila do Promax: um não espera o outro.

## Configuração (`.env` do promax-web-driver)

```
BEES_USER=email do BEES
BEES_PASS='senha do BEES'
# Opcionais:
# BEES_FILIAIS=3,4            (vazio = todas as 8; operação sem acesso é pulada)
# BEES_MOSTRAR_NAVEGADOR=1    (mostra o Edge durante o login)
```

`PROMAX_API_BASE_URL` e `PROMAX_WORKER_TOKEN` são os mesmos do worker do Promax.

## Uso

No dia a dia não precisa abrir nada: o `mainWorker.py` liga este robô sozinho quando o
`BEES_USER` está preenchido. A agenda e o botão **Atualizar BEES** ficam na aba Monitoramento.
Com mais de um PC configurado, a central chama um por vez.

Para testar o login uma vez, dê dois cliques em `LER_BEES.bat`, ou:

```powershell
cd bees-web-driver
..\venv\Scripts\python.exe cli.py --mostrar
```

## Como funciona

1. O Edge abre o portal e entra com e-mail e senha.
2. O robô usa o token que o próprio portal recebeu, só em memória. Quando vence, entra de novo.
3. Busca a lista de rotas de todas as operações e, só das que mudaram, as visitas. São até 5 chamadas
   ao mesmo tempo. Como o faturamento é uma vez por dia, notas e produtos são lidos uma vez por rota;
   só voltam a ser pedidos se houver devolução ou reagendamento (para trazer o motivo) e no fim da rota.
4. Manda para `/api/internal/bees/rotas` apenas os campos que a tela usa.

Senha recusada trava a leitura até um administrador salvar a agenda de novo, para não bloquear a conta. Se o portal pedir código
ou CAPTCHA, ele avisa e não tenta passar.

A API do portal não é oficial: se o BEES mudar, a leitura pode parar. A aba continua com os
dados do Promax e mostra que o BEES está atrasado.
