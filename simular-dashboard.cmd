@echo off
setlocal
pushd "%~dp0"
if not exist "db.demo-rentabilidad.sqlite3" (
    echo No se encontro la base de simulacion.
    popd
    exit /b 1
)
set "DATABASE_URL=sqlite:///db.demo-rentabilidad.sqlite3"
echo Dashboard de simulacion: http://127.0.0.1:8001/rentabilidad/
".venv\Scripts\python.exe" manage.py runserver 127.0.0.1:8001 --noreload --settings=config.settings_demo
popd
