# Comandos manuais

Substitui os `.bat` de teste que ficavam na raiz. Rode no PowerShell, na pasta do projeto.

Antes: **pare o mainWorker** se ele usa o mesmo usuario do Promax. O Promax aceita uma sessao por usuario.

## Testar um grupo ou uma rotina, sem publicar

```powershell
$env:PROMAX_HTTP_GRUPOS = "bot_zap"
.\venv\Scripts\python.exe cli.py relatorios --perfil bot_zap --rotinas 0105070402_BOT --unidade 2210003 --somente-baixar
```

- Troque o grupo nos dois lugares. Sem `PROMAX_HTTP_GRUPOS`, o grupo pode rodar pelo Edge.
- Sem `--rotinas`, roda o grupo inteiro. `--unidade` pode repetir.
- Para os grupos de fechamento, use `cli.py fechamento`.
- Na Liga Entrega, defina antes `$env:PROMAX_REPORT_UNIT = "PATOS"`.
- Lista de grupos e rotinas: `.\venv\Scripts\python.exe cli.py catalogo-relatorios`

## Capturar as telas de uma rotina

Nao gera relatorio. Salva em `data\promax_telas`.

```powershell
.\venv\Scripts\python.exe -m promax_http.capturar_telas 140501 020502
```

## Pedidos (030104)

```powershell
# So le as condicoes de pagamento
.\venv\Scripts\python.exe -m promax_http.pedido_030104 --catalogo
# Passo a passo, sem gravar pedido
.\venv\Scripts\python.exe -m promax_http.explorar_030104 --mapa 123 --vendedor 45 --operacao 1 --cliente 9999 --produto 1234 --qtd 5
```

Com `--salvar`, o `pedido_030104` grava um pedido **real**.

## Nota Fiscal Diversas

Sem `--emitir`, so confere os dados:

```powershell
.\venv\Scripts\python.exe -m promax_http.mapear_nota_fiscal_diversas --unidade 2210003 --operacao 9 --cliente 3007 --perfil-vendas 05 --item 104195
```

Com `--emitir --confirmacao EMITIR`, sai uma nota **real**.

## Cora

```powershell
cd cora-web-driver
..\venv\Scripts\python.exe cli.py executar --operacao grade_estoque --job-id teste --filial 747530
..\venv\Scripts\python.exe cli.py executar --operacao critica --job-id teste
```

## Testes

```powershell
.\venv\Scripts\python.exe -m pytest tests -q
```
