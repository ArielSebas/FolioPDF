; Copyright (C) 2026 Ariel Sebastian Cuenca Paillacho
; FolioPDF se distribuye bajo GNU AGPL-3.0 (ver LICENSE).
; Instalador de FolioPDF con Inno Setup 6.
;
; Empaqueta la carpeta de salida de PyInstaller (--onedir) o de Nuitka (--standalone).
; Normalmente se compila con scripts\build_installer.ps1, que pasa la versión y la carpeta:
;   ISCC.exe /DAppVersion=0.3.0 /DSourceDir=C:\ruta\dist\pyinstaller\FolioPDF folio.iss
;
; - Instalación por usuario sin permisos de administrador (se puede elegir para todos).
; - Asociación de .pdf como opción "Abrir con": registra FolioPDF entre los programas
;   disponibles sin quitar el visor predeterminado; Windows pregunta a la persona usuaria.
; - La desinstalación conserva la configuración (%APPDATA%\FolioPDF) y borra los datos locales
;   que genera la aplicación en %LOCALAPPDATA%\FolioPDF: temporales (tmp), registro (logs), el
;   diario de temporales, el historial de archivos recientes (recent_files.json) y los candados
;   de instancia. Quita la carpeta si queda vacía.
; - Licencia y avisos: LICENSE (GNU AGPL-3.0) y THIRD_PARTY_NOTICES.txt quedan en {app}.
; - Avisos de terceros: se muestran al terminar la instalación y quedan en
;   {app}\THIRD_PARTY_NOTICES.txt. Salen de la copia versionada en packaging\, así que el
;   instalador se genera aunque third_party\tesseract\licenses no esté montado (sin OCR).

#ifndef AppVersion
  #define AppVersion "0.3.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\..\dist\pyinstaller\FolioPDF"
#endif

#define AppName "FolioPDF"
#define AppExe "FolioPDF.exe"
#define ProgId "FolioPDF.Document"
#define NoticesFile "..\THIRD_PARTY_NOTICES.txt"
#define LicenseFile "..\..\LICENSE"
#define IconFile "..\..\src\ui\resources\FolioPDF.ico"
#define Publisher "Ariel Sebastian Cuenca Paillacho"
#define RepoUrl "https://github.com/ArielSebas/FolioPDF"

[Setup]
AppId={{6F2C3A9E-4B1D-4E8A-9C57-2D8E1F0B7A43}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#Publisher}
SetupIconFile={#IconFile}
AppPublisherURL={#RepoUrl}
AppSupportURL={#RepoUrl}/issues
AppUpdatesURL={#RepoUrl}/releases
AppCopyright=Copyright (C) 2026 {#Publisher}
VersionInfoCompany={#Publisher}
VersionInfoCopyright=Copyright (C) 2026 {#Publisher}
VersionInfoDescription={#AppName}
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\..\dist\installer
OutputBaseFilename=FolioPDF-{#AppVersion}-instalador
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExe},0
UninstallDisplayName={#AppName}
ChangesAssociations=yes
CloseApplications=yes
InfoAfterFile={#NoticesFile}

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "pdfassoc"; Description: "Ofrecer FolioPDF para abrir archivos PDF"; GroupDescription: "Archivos PDF:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#NoticesFile}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#LicenseFile}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"; Tasks: desktopicon
Name: "{autoprograms}\{#AppName} - Avisos de terceros"; Filename: "{app}\THIRD_PARTY_NOTICES.txt"
Name: "{autoprograms}\{#AppName} - Licencia"; Filename: "{app}\LICENSE"

[Registry]
; Tipo de documento propio de FolioPDF.
Root: HKA; Subkey: "Software\Classes\{#ProgId}"; ValueType: string; ValueName: ""; ValueData: "Documento PDF"; Flags: uninsdeletekey; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\{#ProgId}\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\{#AppExe},0"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\{#ProgId}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: pdfassoc
; .pdf -> "Abrir con" FolioPDF (no cambia el programa predeterminado).
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "{#ProgId}"; ValueData: ""; Flags: uninsdeletevalue; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "{#AppName}"; Flags: uninsdeletekey; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\SupportedTypes"; ValueType: string; ValueName: ".pdf"; ValueData: ""; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\Applications\{#AppExe}\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: pdfassoc

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\{#AppName}\tmp"
Type: filesandordirs; Name: "{localappdata}\{#AppName}\logs"
Type: files; Name: "{localappdata}\{#AppName}\temp_journal.json*"
Type: files; Name: "{localappdata}\{#AppName}\recent_files.json*"
Type: files; Name: "{localappdata}\{#AppName}\instance-*.lock"
Type: dirifempty; Name: "{localappdata}\{#AppName}"

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
