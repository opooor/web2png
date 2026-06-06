@echo off
echo Stopping E-ink Screenshot Service...
for /f "tokens=2" %%a in ('tasklist /fi "imagename eq python.exe" /fo list ^| findstr /i "PID"') do (
    wmic process where "ProcessId=%%a" get CommandLine 2>nul | findstr /i "app.py" >nul && taskkill /f /pid %%a >nul 2>&1
)
timeout /t 2 /nobreak >nul
echo Starting E-ink Screenshot Service...
cd /d d:\WEB2PNG\eink-screenshot
start "" "C:\Users\Administrator\AppData\Roaming\TRAE SOLO CN\ModularData\ai-agent\vm\tools\python\python.exe" app.py
echo E-ink Screenshot Service restarted.
echo Access: http://localhost:8964
pause
