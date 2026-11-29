@echo off
chcp 65001 >nul
cd /d "%~dp0\.."
set "ROOT=%CD%"
> "%~dp0arka_plan_baslat.vbs" echo Set sh = CreateObject("WScript.Shell")
>> "%~dp0arka_plan_baslat.vbs" echo sh.CurrentDirectory = "%ROOT%"
>> "%~dp0arka_plan_baslat.vbs" echo sh.Environment("PROCESS")("TRADEOFFICE_NO_BROWSER") = "1"
>> "%~dp0arka_plan_baslat.vbs" echo sh.Run """%ROOT%\.venv\Scripts\pythonw.exe"" -m app", 0, False
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Startup')+'\Trade Office Lab.lnk');$s.TargetPath='%~dp0arka_plan_baslat.vbs';$s.WorkingDirectory='%ROOT%';$s.Save()"
echo.
echo  Tamam: Windows her acildiginda Trade Office Lab arka planda baslayacak.
echo  Paneli acmak icin masaustu kisayolunu ya da http://127.0.0.1:8765 adresini kullan.
echo.
echo  NOT: Bilgisayar uykuya gecerse kayit durur. 7/24 icin "Ayarlar ^> Guc ^> Uyku: Hicbir zaman"
echo  yap ya da 5_UYKUYU_KAPAT.bat dosyasini calistir.
pause
