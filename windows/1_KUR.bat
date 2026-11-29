@echo off
chcp 65001 >nul
title Trade Office Lab - Kurulum
cd /d "%~dp0\.."
echo.
echo  === Trade Office Lab kurulumu ===
echo.
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY ( where python >nul 2>nul && set "PY=python" )
if not defined PY (
  echo Python bulunamadi. Windows Paket Yoneticisi ^(winget^) ile Python 3.12 kuruluyor...
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  echo.
  echo Python kuruldu. Bu pencereyi kapatip KURULUM.bat dosyasini TEKRAR calistir.
  pause
  exit /b 0
)
echo [1/4] Sanal ortam olusturuluyor...
%PY% -m venv .venv || goto :err
echo [2/4] Paketler kuruluyor (birkac dakika surebilir)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements-app.txt || goto :err
echo [3/4] Buluttan gelen veriler kopyalaniyor (varsa)...
if exist "data\raw" robocopy "data\raw" "%USERPROFILE%\TradeOfficeLab\data\raw" /E /XO /NFL /NDL /NJH /NJS >nul
if exist "data\raw_pools" robocopy "data\raw_pools" "%USERPROFILE%\TradeOfficeLab\data\raw_pools" /E /XO /NFL /NDL /NJH /NJS >nul
if exist "reports" robocopy "reports" "%USERPROFILE%\TradeOfficeLab\reports" /E /XO /NFL /NDL /NJH /NJS >nul
echo [4/4] Masaustu kisayolu olusturuluyor...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Trade Office Lab.lnk');$s.TargetPath='%~dp02_BASLAT.bat';$s.WorkingDirectory='%~dp0';$s.WindowStyle=7;$s.Save()"
echo.
echo  Kurulum tamam. Masaustundeki "Trade Office Lab" kisayolu ile baslatabilirsin.
echo  7/24 calismasi icin 3_OTOMATIK_BASLAT_AC.bat dosyasini da calistir.
echo.
pause
exit /b 0
:err
echo.
echo  HATA: kurulum tamamlanamadi. Bu pencerenin ekran goruntusunu gonder.
pause
exit /b 1
