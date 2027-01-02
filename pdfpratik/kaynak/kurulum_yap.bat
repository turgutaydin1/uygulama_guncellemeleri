@echo off
setlocal
cd /d "%~dp0"
title PDFPratik dagitim dosyalari hazirlaniyor
if not exist ".venv\tam2.ok" (
  echo Once baslat.bat dosyasini bir kez calistir, sonra bunu tekrar ac.
  pause
  exit /b 1
)
set "PY=.venv\Scripts\python.exe"
:closed
if exist "tools\acik_mi.py" "%PY%" tools\acik_mi.py
if errorlevel 1 (
  echo PDFPratik acik. Isini kaydedip PDFPratik'i kapat, sonra burada bir tusa bas.
  pause
  goto closed
)
if exist "guncelleme.zip" (
  echo Yeni surum yerlestiriliyor...
  "%PY%" -c "import zipfile, os; z = zipfile.ZipFile('guncelleme.zip'); z.extractall('.'); z.close(); os.remove('guncelleme.zip')" || goto fail
)
"%PY%" -c "import shutil,sys; b=shutil.disk_usage('.').free/1e9; print('Bos yer: %%.1f GB' %% b); sys.exit(b < 2.5)"
if errorlevel 1 (
  echo Diskte en az 2,5 GB bos yer gerekiyor. Biraz yer acip tekrar dene.
  pause
  exit /b 1
)
echo [1/6] Paketleme araci hazirlaniyor...
"%PY%" -m pip install --disable-pip-version-check -q -r requirements.txt "pyinstaller>=6.10" || goto fail
echo [2/6] Guncelleme anahtari denetleniyor...
"%PY%" tools\yayin.py anahtar || goto fail
echo [3/6] PDFPratik.exe hazirlaniyor. 5-10 dakika surebilir, pencereyi kapatma...
if exist "cikti\GitHub" rmdir /s /q "cikti\GitHub"
"%PY%" -m PyInstaller --noconfirm --clean --log-level ERROR --distpath cikti --workpath "%TEMP%\pdfpratik_yapim" kurulum\PDFPratik.spec || goto fail
rmdir /s /q "%TEMP%\pdfpratik_yapim" 2>nul
echo [4/6] Hazirlanan program sinaniyor...
start "" /wait "cikti\PDFPratik\PDFPratik.exe" --sina "%~dp0cikti\sinama.txt"
if errorlevel 1 (
  type "cikti\sinama.txt"
  goto fail
)
type "cikti\sinama.txt"
echo [5/6] Portable surum paketleniyor...
"%PY%" tools\yayin.py tasinabilir || goto fail
for /f %%v in ('%PY% -c "from core.version import APP_VERSION; print(APP_VERSION)"') do set "SURUM=%%v"
echo [6/6] Kurulum programi hazirlaniyor...
call :find
if not defined ISCC (
  echo.
  echo Kurulum programi icin ucretsiz Inno Setup araci gerekiyor.
  choice /C EH /M "Microsoft'un winget araciyla indirilip kurulsun mu? E=Evet H=Hayir"
  if errorlevel 2 goto nosetup
  winget install -e --id JRSoftware.InnoSetup --scope user
  call :find
)
if not defined ISCC goto nosetup
"%ISCC%" /Q "/DSurum=%SURUM%" kurulum\PDFPratik.iss || goto fail
"%PY%" tools\yayin.py yayin || goto fail
echo.
echo HAZIR. Acilan klasorde kurulum dosyasi ve portable surum var.
explorer "%~dp0cikti\GitHub\1_Releases"
pause
exit /b 0

:nosetup
echo.
echo Portable surum hazir. Kurulum dosyasi icin Inno Setup gerekiyor.
explorer "%~dp0cikti"
pause
exit /b 0

:find
set "ISCC="
for %%d in ("%LOCALAPPDATA%\Programs\Inno Setup 6" "%ProgramFiles(x86)%\Inno Setup 6" "%ProgramFiles%\Inno Setup 6" "%LOCALAPPDATA%\Programs\Inno Setup 7" "%ProgramFiles%\Inno Setup 7") do if not defined ISCC if exist "%%~d\ISCC.exe" set "ISCC=%%~d\ISCC.exe"
exit /b 0

:fail
echo.
echo Hazirlanamadi. Bu pencerenin ekran goruntusunu Claude'a gonder.
pause
exit /b 1
