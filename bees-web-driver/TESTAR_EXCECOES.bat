@echo off
rem So para testar o acesso ao BEES One, mostrando o login. Nao grava nada.
cd /d "%~dp0"
"..\venv\Scripts\python.exe" excecoes.py --mostrar
pause
