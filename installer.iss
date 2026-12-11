; Installeur PDF Studio (Inno Setup 6) — construit par build.bat
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId=PDFStudio
AppName=PDF Studio
AppVersion={#AppVersion}
AppPublisher=ACL
AppPublisherURL=https://github.com/acl42-fr/pdf-studio
DefaultDirName={localappdata}\Programs\PDF Studio
DefaultGroupName=PDF Studio
DisableProgramGroupPage=yes
DisableDirPage=auto
; installation dans le profil : aucun droit administrateur demandé
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=PDF-Studio-Setup-{#AppVersion}
SetupIconFile=assets\pdfstudio.ico
UninstallDisplayIcon={app}\PDF Studio.exe
UninstallDisplayName=PDF Studio
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le Bureau"; Flags: unchecked

[InstallDelete]
; évite de garder des fichiers d'une ancienne version
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\PDF Studio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\PDF Studio"; Filename: "{app}\PDF Studio.exe"
Name: "{userdesktop}\PDF Studio"; Filename: "{app}\PDF Studio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\PDF Studio.exe"; Description: "Lancer PDF Studio"; Flags: nowait postinstall skipifsilent
; mise à jour automatique (installation silencieuse) : relance l'appli
Filename: "{app}\PDF Studio.exe"; Flags: nowait; Check: WizardSilent

[UninstallRun]
Filename: "{app}\PDF Studio.exe"; Parameters: "--unregister"; Flags: waituntilterminated runhidden; RunOnceId: "Unregister"
