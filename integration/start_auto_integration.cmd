@echo off
rem Starts the automatic re-integration watcher with the Power BI Desktop refresh hook.
rem Non-secret settings only. The PostgreSQL password is read by libpq from the user's pgpass file.
rem Stop it with Ctrl+C in its window, or: schtasks /End /TN "NYC Waste Auto Integration"
setlocal
cd /d "%~dp0.."
set "PYTHONPATH=%CD%\.local_packages"
set "PGHOST=127.0.0.1"
set "PGPORT=5432"
set "PGDATABASE=nyc_waste_management"
set "PGUSER=postgres"
set "PGPASSFILE=%APPDATA%\postgresql\pgpass.conf"
set "MONGODB_URI=mongodb://127.0.0.1:27017"
python -B integration\auto_integrate.py --on-publish "powershell -NoProfile -ExecutionPolicy Bypass -File powerbi\refresh_desktop.ps1" %*
