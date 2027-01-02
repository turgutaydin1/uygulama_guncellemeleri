@echo off
setlocal
cd /d "%~dp0"
title PDFPratik Microsoft Store paketi
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Once baslat.bat dosyasini bir kez calistir, sonra bunu tekrar ac.
  pause
  exit /b 1
)
echo Magaza paketi hazirlaniyor. 1-3 dakika surebilir, pencereyi kapatma...
"%PY%" tools\magaza.py paket || goto fail
echo.
echo PAKET HAZIR. Acilan klasordeki PDFPratik_Store dosyasi Partner Center'a yuklenecek.
explorer "%~dp0cikti"
pause
exit /b 0

:fail
echo.
echo Hazirlanamadi. Bu pencerenin ekran goruntusunu Claude'a gonder.
pause
exit /b 1
