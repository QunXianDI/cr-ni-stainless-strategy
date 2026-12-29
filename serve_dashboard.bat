@echo off
chcp 65001 >nul
cd /d "%~dp0"
start "dashboard-server" /min cmd /c "python -m http.server 8765 --directory output"
timeout /t 2 /nobreak >nul
start "" "http://localhost:8765/dashboard.html"
