@echo off
setlocal
cd /d "C:\Users\cadcom.patos\Documents\promax-web-driver"

set "PYTHON_EXE=%CD%\venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=%CD%\.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=python"

echo.
echo TESTE HTTP - NOTA FISCAL DIVERSAS PW02072C
echo Unidade: 2210003 - Patos
echo Operacao: 9
echo Finalidade: Normal
echo Cliente: 3007
echo Grupo Perfil de Vendas: 05 - Segmentada
echo Item: 104195
echo.
echo Este teste NAO emite nota e NAO abre o Edge.
echo.
"%PYTHON_EXE%" -m promax_http.mapear_nota_fiscal_diversas --unidade 2210003 --operacao 9 --cliente 3007 --perfil-vendas 05 --item 104195
echo.
pause
