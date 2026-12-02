@echo off
chcp 65001 >nul
cd /d "%~dp0"

REM Stop any stale previous overlay/server instances cleanly
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*desktop_overlay_win.pyw*' -or $_.CommandLine -like '*server.py*8765*' -or $_.CommandLine -like '*nebula_hud_srv.ps1*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>nul

python --version >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    python -c "import webview" >nul 2>nul
    if errorlevel 1 (
        python -m pip install pywebview --quiet
    )
    start "" pythonw "%~dp0server.py" --port 8765 --log-file "%~dp0server.log"
    REM Wait up to 8s for 127.0.0.1:8765/healthz to be ready before opening overlay
    powershell -NoProfile -Command "$end = (Get-Date).AddSeconds(8); while ((Get-Date) -lt $end) { try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8765/healthz' -TimeoutSec 1 -UseBasicParsing; if ($r.StatusCode -eq 200) { exit 0 } } catch {}; Start-Sleep -Milliseconds 350 }; exit 0" >nul 2>nul
    start "" pythonw "%~dp0desktop_overlay_win.pyw" --width 1100 --height 680 --stop-server-on-exit
    exit /b 0
)

powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0launch_hud.ps1"
exit /b 0
