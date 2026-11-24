@echo off
cd /d "%~dp0backend"
".venv\Scripts\python.exe" wsgi.py
pause