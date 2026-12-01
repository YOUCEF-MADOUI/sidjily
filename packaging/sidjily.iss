; Setup de SIDJILY (Inno Setup 6). Construit par packaging\build_setup.ps1, qui fournit
; SourceDir (dossier dist\SIDJILY, Chromium inclus), OutputDir et AppVersion.
#ifndef SourceDir
  #define SourceDir "..\dist\SIDJILY"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif
#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6F1E2A4B-5C3D-4E8F-9A1B-2C3D4E5F6A7B}
AppName=SIDJILY
AppVersion={#AppVersion}
AppVerName=SIDJILY {#AppVersion}
AppPublisher=Projet SIDJILY
; Installation pour l'utilisateur courant : aucun droit administrateur n'est demandé.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\SIDJILY
DefaultGroupName=SIDJILY
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\SIDJILY.exe
UninstallDisplayName=SIDJILY
OutputDir={#OutputDir}
OutputBaseFilename=SIDJILY-Setup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=4
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; SIDJILY doit être fermé pour être mis à jour ou désinstallé.
CloseApplications=yes

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le Bureau"; GroupDescription: "Raccourcis :"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\SIDJILY"; Filename: "{app}\SIDJILY.exe"; WorkingDir: "{app}"
Name: "{group}\Désinstaller SIDJILY"; Filename: "{uninstallexe}"
Name: "{userdesktop}\SIDJILY"; Filename: "{app}\SIDJILY.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\SIDJILY.exe"; Description: "Lancer SIDJILY"; Flags: nowait postinstall skipifsilent

; Les recherches, fiches et la connexion Sidjilcom (%LOCALAPPDATA%\SIDJILY) sont conservées
; à la désinstallation : réinstaller SIDJILY les retrouve.
