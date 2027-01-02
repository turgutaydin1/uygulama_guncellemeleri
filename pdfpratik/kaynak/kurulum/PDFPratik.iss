; Inno Setup tarifi: normal Windows kurulumu (başta sorar: yalnızca benim için / herkes için, Türkçe)
#ifndef Surum
  #define Surum "1.0.0"
#endif

[Setup]
AppId={{7C0B1A52-6E0B-4C0E-9B63-5D0E5B1E8A41}
AppName=PDFPratik
AppVersion={#Surum}
AppPublisher=Turgut Aydın
AppCopyright=© 2026 Turgut Aydın
VersionInfoVersion={#Surum}
DefaultDirName={autopf}\PDFPratik
DefaultGroupName=PDFPratik
DisableProgramGroupPage=yes
; Yalnızca benim için: izin istemez, kullanıcı klasörü. Herkes için: yönetici izni ister, Program Files.
; Güncellemede ilk seçim kendiliğinden korunur.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
UsePreviousPrivileges=yes
OutputDir=..\cikti
OutputBaseFilename=PDFPratik_Kurulum_{#Surum}
SetupIconFile=..\assets\icons\pdfpratik_icon.ico
UninstallDisplayIcon={app}\PDFPratik.exe
UninstallDisplayName=PDFPratik
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "tr"; MessagesFile: "compiler:Languages\Turkish.isl"

[Tasks]
Name: "masaustu"; Description: "Masaüstüne kısayol koy"
Name: "birlikteac"; Description: "PDF dosyalarına sağ tıklayınca “Birlikte aç” listesinde göster"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\cikti\PDFPratik\PDFPratik.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\cikti\PDFPratik\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\PDFPratik"; Filename: "{app}\PDFPratik.exe"
Name: "{autodesktop}\PDFPratik"; Filename: "{app}\PDFPratik.exe"; Tasks: masaustu

[Registry]
Root: HKA; Subkey: "Software\Classes\PDFPratik.Belge"; ValueType: string; ValueData: "PDF Belgesi"; Flags: uninsdeletekey; Tasks: birlikteac
Root: HKA; Subkey: "Software\Classes\PDFPratik.Belge\DefaultIcon"; ValueType: string; ValueData: "{app}\PDFPratik.exe,0"; Tasks: birlikteac
Root: HKA; Subkey: "Software\Classes\PDFPratik.Belge\shell\open\command"; ValueType: string; ValueData: """{app}\PDFPratik.exe"" ""%1"""; Tasks: birlikteac
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "PDFPratik.Belge"; ValueData: ""; Flags: uninsdeletevalue; Tasks: birlikteac

[UninstallRun]
Filename: "{app}\PDFPratik.exe"; Parameters: "--menu-kaldir"; RunOnceId: "SagTikMenusu"; Flags: runhidden

[Run]
Filename: "{app}\PDFPratik.exe"; Parameters: "--menu-kur"; Flags: runhidden runasoriginaluser
Filename: "{app}\PDFPratik.exe"; Description: "PDFPratik'i şimdi aç"; Flags: nowait postinstall skipifsilent
; Programın içinden güncellenince (sessiz kurulum) yeniden açılır
Filename: "{app}\PDFPratik.exe"; Flags: nowait runasoriginaluser; Check: WizardSilent

[Code]
// İzinsiz kurulumda Program Files seçilirse kurulum yarıda "erişim engellendi" vermesin, baştan anlatsın
function NextButtonClick(CurPageID: Integer): Boolean;
var
  Folder: String;
begin
  Result := True;
  if (CurPageID = wpSelectDir) and not IsAdminInstallMode then
  begin
    Folder := Lowercase(AddBackslash(WizardDirValue));
    if (Pos(Lowercase(AddBackslash(ExpandConstant('{commonpf64}'))), Folder) = 1) or
       (Pos(Lowercase(AddBackslash(ExpandConstant('{commonpf32}'))), Folder) = 1) then
    begin
      MsgBox('Program Files klasörüne kurmak için yönetici izni gerekir.' + #13#10#13#10 +
             'Kurulumu kapatıp yeniden aç ve başta "Tüm kullanıcılar için" seçeneğini seç. ' +
             'Ya da buradaki önerilen klasörü değiştirme.', mbInformation, MB_OK);
      Result := False;
    end;
  end;
end;
