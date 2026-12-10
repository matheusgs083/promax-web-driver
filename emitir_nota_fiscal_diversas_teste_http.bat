@echo off
setlocal
cd /d "C:\Users\cadcom.patos\Documents\promax-web-driver"

set "PYTHON_EXE=%CD%\venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=%CD%\.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=python"

echo.
echo EMISSAO DE TESTE - NOTA FISCAL DIVERSAS PW02072C
echo Unidade: 2210003 - Patos
echo Operacao: 9 - Remessa de vasilhame
echo Finalidade: Normal
echo Cliente: 3007
echo Perfil de vendas: 05 - Segmentada
echo Item: 104195 - PALLET PBR1
echo Quantidade: 20,00
echo Impressora: 302 - NFeX_VendasPT
echo Total esperado: R$ 440,00
echo.
echo ATENCAO: esta acao emite uma Nota Fiscal eletrônica real no Promax.
set /p "CONFIRMA=Digite EMITIR para confirmar a emissao: "
if /I not "%CONFIRMA%"=="EMITIR" (
  echo Emissao cancelada. Nenhuma nota foi emitida.
  pause
  exit /b 1
)

"%PYTHON_EXE%" -m promax_http.mapear_nota_fiscal_diversas --unidade 2210003 --operacao 9 --cliente 3007 --perfil-vendas 05 --item 104195 --quantidade 20,00 --impressora 302 --emitir --confirmacao EMITIR
set "CODIGO=%ERRORLEVEL%"
echo.
echo O ultimo JSON exibido e o retorno compacto para o worker.
echo O detalhamento tecnico fica em logs\promax_http\...\resultado.json
pause
exit /b %CODIGO%
