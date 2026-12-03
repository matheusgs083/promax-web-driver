@echo off
cd /d "%~dp0"
call venv\Scripts\activate.bat
echo Baixa 01200147 (motoristas) e 01200148 (ajudantes) de Patos e Sume e publica em Bot Zap\01200147 e \01200148.
echo ATENCAO: se o mainWorker usa o mesmo usuario Promax, pare-o antes (1 sessao por usuario).
echo.
set PROMAX_HTTP_GRUPOS=bot_zap
python cli.py relatorios --perfil bot_zap --rotinas 01200147_BOT 01200148_BOT --unidade 2210003 --unidade 2210004 --publicar
echo.
echo CODIGO_SAIDA=%ERRORLEVEL%
pause
