@echo off
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like '*-m app*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo Trade Office Lab durduruldu.
pause
