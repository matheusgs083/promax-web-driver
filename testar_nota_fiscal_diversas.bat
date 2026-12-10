@echo off
setlocal
cd /d "C:\Users\cadcom.patos\Documents\promax-web-driver"

set "PYTHON_EXE=%CD%\venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=%CD%\.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=python"

"%PYTHON_EXE%" -m entrypoints.tools.teste_nota_fiscal_diversas
pause
