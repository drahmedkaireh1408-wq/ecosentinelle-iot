@echo off
cd /d "%~dp0backend"
".venv\Scripts\waitress-serve.exe" --host=127.0.0.1 --port=5001 wsgi:app
pause