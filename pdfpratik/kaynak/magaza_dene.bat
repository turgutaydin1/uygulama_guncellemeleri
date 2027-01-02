@echo off
cd /d "%~dp0"
title PDFPratik Magaza surumu denemesi
if not exist "cikti\msix\AppxManifest.xml" (
  echo Once magaza_yap.bat dosyasini calistir.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Add-AppxPackage -Register 'cikti\msix\AppxManifest.xml' -ErrorAction Stop; exit 0 } catch { Write-Host $_.Exception.Message; exit 1 }"
if errorlevel 1 (
  echo.
  echo Kurulamadi. Bu pencerenin ekran goruntusunu Claude'a gonder.
  pause
  exit /b 1
)
echo.
echo KURULDU. Baslat menusunden PDFPratik'i ac, bir PDF dosyasina sag tiklayip menuyu dene.
pause
