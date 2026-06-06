@echo off
taskkill /f /fi "WINDOWTITLE eq E-ink Screenshot Tool*" >nul 2>&1
for /f "tokens=2" %%a in ('tasklist /fi "imagename eq python.exe" /fo list ^| findstr /i "PID"') do (
    wmic process where "ProcessId=%%a" get CommandLine 2>nul | findstr /i "app.py" >nul && taskkill /f /pid %%a >nul 2>&1
)
echo E-ink Screenshot Service stopped.
pause
