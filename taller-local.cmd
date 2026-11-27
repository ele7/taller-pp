@echo off
setlocal
pushd "%~dp0"
".venv\Scripts\python.exe" manage.py runserver 127.0.0.1:8002 --settings=config.settings_local
popd
