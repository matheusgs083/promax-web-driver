@echo off
setlocal
cd /d "C:\Users\cadcom.patos\Documents\promax-web-driver"

set "PYTHON_EXE=%CD%\venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=%CD%\.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=python"

echo.
echo MAPEAMENTO HTTP PW02072C - NAO EMITE NOTA
echo Operacao 9 ^| Cliente 3007 ^| Perfil Segmentada ^| Item 104195
echo O rastro sera gravado em logs\promax_http\.
echo.
"%PYTHON_EXE%" -m promax_http.mapear_nota_fiscal_diversas --unidade 2210003 --operacao 9 --cliente 3007 --perfil-vendas 05 --item 104195
echo.
pause
