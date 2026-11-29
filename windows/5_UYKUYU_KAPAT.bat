@echo off
echo Bilgisayar prize takiliyken uykuya gecmeyecek (ekran yine kapanabilir).
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
echo Tamam.
pause
