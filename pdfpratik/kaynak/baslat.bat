@echo off
setlocal
cd /d "%~dp0"
title PDFPratik
if exist "guncelleme.zip" if exist ".venv\Scripts\python.exe" (
  echo Yeni surum yerlestiriliyor...
  ".venv\Scripts\python.exe" -c "import zipfile, os; z = zipfile.ZipFile('guncelleme.zip'); z.extractall('.'); z.close(); os.remove('guncelleme.zip')"
  if errorlevel 1 goto unpack
)
if exist ".venv\tam2.ok" goto run

set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 && set "PY=python"
if not defined PY (
  echo Python 3.11 veya daha yenisi bulunamadi.
  echo https://www.python.org/downloads/ adresinden kurup bu dosyayi tekrar ac.
  pause
  exit /b 1
)

echo PDFPratik icin gerekli paketler kuruluyor. Birkac dakika surebilir, pencereyi kapatma...
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check "PySide6-Essentials>=6.7.0" "PyMuPDF==1.28.2" "numpy>=1.26" "Pillow>=10.3.0" "requests>=2.31.0" "packaging>=24.0" "pdf2docx>=0.5.8" "openpyxl>=3.1.2" "pdfplumber>=0.11.0" "pywin32>=306"
if errorlevel 1 goto fail
echo ok> ".venv\tam2.ok"

:run
if exist "ui\compress_dialog.py" del "ui\compress_dialog.py"
start "" ".venv\Scripts\pythonw.exe" main.py %*
exit /b 0

:unpack
echo.
echo Yeni surum yerlestirilemedi. PDFPratik aciksa kapatip tekrar dene.
pause
exit /b 1

:fail
echo.
echo Kurulum tamamlanamadi. Internet baglantini kontrol edip tekrar dene.
pause
exit /b 1
