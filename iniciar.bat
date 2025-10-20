@echo off
title Servidor Django Portable
REM ==========================
REM INICIAR SERVIDOR DJANGO PORTABLE (SILENCIOSO)
REM ==========================

REM --- 1. IR AL DIRECTORIO DEL PROYECTO (MISMO DONDE ESTÁ ESTE BAT) ---
cd /d "%~dp0"

REM --- 2. AÑADIR EL DIRECTORIO ACTUAL AL PYTHONPATH ---
set PYTHONPATH=%CD%

REM --- 3. CONFIGURAR SETTINGS DE DJANGO ---
set DJANGO_SETTINGS_MODULE=central_proyect.settings.dev

REM --- 4. COMPROBAR PYTHON EMBEBIDO ---
if not exist "python-3.7.9-embed-amd64\python.exe" (
    echo ❌ ERROR: No se encontró el intérprete embebido en:
    echo %CD%\python-3.7.9-embed-amd64\python.exe
    pause
    exit /b
)

REM --- 5. MOSTRAR INFO ---
echo ==============================================
echo 🚀 Iniciando servidor Django portable...
echo PYTHONPATH: %PYTHONPATH%
echo SETTINGS: %DJANGO_SETTINGS_MODULE%
echo ==============================================

REM --- 6. EJECUTAR DJANGO EN SEGUNDO PLANO ---
start /min "" "python-3.7.9-embed-amd64\python.exe" "Proyect\manage.py" runserver 0.0.0.0:8000

REM --- 7. ESPERAR UNOS SEGUNDOS PARA QUE ARRANQUE EL SERVIDOR ---
timeout /t 5 /nobreak >nul

REM --- 8. ABRIR EL NAVEGADOR AUTOMÁTICAMENTE ---
start "" "http://127.0.0.1:8000/"

REM --- 9. MENSAJE FINAL ---
echo Servidor Django iniciado en http://127.0.0.1:8000/
echo Puedes cerrar esta ventana (el servidor seguirá corriendo).
exit
