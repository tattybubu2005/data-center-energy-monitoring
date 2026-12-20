@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" goto checkenv
echo Настройка виртуального окружения Python...
py -3.12 -V >nul 2>&1
if not errorlevel 1 (
    py -3.12 -m venv .venv
    goto checkenv
)
py -3 -c "import sys; assert sys.version_info >= (3,11)" >nul 2>&1
if not errorlevel 1 (
    py -3 -m venv .venv
    goto checkenv
)
python -c "import sys; assert sys.version_info >= (3,11)" >nul 2>&1
if errorlevel 1 goto nopy
python -m venv .venv
:checkenv
if not exist ".venv\Scripts\python.exe" goto failed
set "PY=.venv\Scripts\python.exe"
"%PY%" -c "import fastapi, uvicorn, cryptography, python_multipart, httpx, sqlite3; assert hasattr(sqlite3.Connection, 'serialize')" >nul 2>&1
if not errorlevel 1 goto startapp
echo Для первой установки библиотек нужен интернет.
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto failed
:startapp
echo Адрес приложения http://127.0.0.1:8765
echo Не закрывайте окно. Для остановки нажмите Ctrl+C.
"%PY%" main.py
if errorlevel 1 goto failed
exit /b 0
:nopy
echo Не найден Python. Установите Python 3.12 с python.org и включите Add Python to PATH.
pause
exit /b 1
:failed
echo Не удалось запустить программу. Проверьте ошибку выше и инструкцию README.md.
pause
exit /b 1
