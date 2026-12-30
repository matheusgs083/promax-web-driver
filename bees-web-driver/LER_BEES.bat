@echo off
rem So para testar: le uma vez, mostrando o login. No dia a dia quem chama e o worker, pela aba Monitoramento.
cd /d "%~dp0"
"..\venv\Scripts\python.exe" cli.py --mostrar
pause
