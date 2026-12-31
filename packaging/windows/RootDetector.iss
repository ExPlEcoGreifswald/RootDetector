; Per-user Windows package. User data in LOCALAPPDATA\RootDetector is retained
; on upgrade and uninstall. Compile with ISCC.exe after build.py --installer-payload.
#ifndef SourceDir
#ifdef Online
  #define SourceDir "..\..\builds\RootDetector-Windows-online-payload"
#else
  #define SourceDir "..\..\builds\RootDetector-Windows-installer-payload"
#endif
#endif
#ifndef HelperDir
  #define HelperDir "..\..\builds\RootDetector-Windows-component-helper"
#endif
#ifndef CatalogPath
  #define CatalogPath "..\..\builds\RootDetector-Windows-components.json"
#endif
#ifndef AppVersion
  #define AppVersion "0.0.0-dev"
#endif

[Setup]
AppId={{C4886A85-376C-4C2A-BD59-956A8A3CA12F}
AppName=Root Detector
AppMutex=Local\RootDetector-C4886A85-376C-4C2A-BD59-956A8A3CA12F
AppVersion={#AppVersion}
AppPublisher=Experimental Plant Ecology, University of Greifswald
DefaultDirName={localappdata}\Programs\RootDetector
DefaultGroupName=Root Detector
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\builds
#ifdef Online
OutputBaseFilename=RootDetector-Windows-Online-Setup
Compression=lzma2/normal
#else
OutputBaseFilename=RootDetector-Windows-Setup
; Keep RC9's compression level for the large GPU payload. Using normal here
; made the offline download larger even after removing build libraries.
Compression=lzma2/max
#endif
SolidCompression=yes
SetupIconFile=RootDetector.ico
UninstallDisplayIcon={app}\RootDetector.exe
CloseApplications=no
RestartApplications=no

[InstallDelete]
; Remove shortcuts installed under the previous visible name during upgrades.
Type: files; Name: "{autoprograms}\RootDetector.lnk"
Type: files; Name: "{autoprograms}\RootDetector (browser fallback).lnk"
Type: files; Name: "{autodesktop}\RootDetector.lnk"

[Files]
#ifdef Online
; Extract the pinned helper and catalog before Setup touches the installation.
Source: "{#HelperDir}\*"; DestDir: "{tmp}\rdtools"; Flags: dontcopy noencryption recursesubdirs
Source: "{#CatalogPath}"; DestDir: "{tmp}\rdtools"; DestName: "components.json"; Flags: dontcopy noencryption
Source: "{tmp}\components\*"; DestDir: "{app}"; Flags: external recursesubdirs ignoreversion
#endif
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Root Detector"; Filename: "{app}\RootDetector.exe"; WorkingDir: "{app}"
Name: "{autoprograms}\Root Detector (browser fallback)"; Filename: "{app}\main\main.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\Root Detector"; Filename: "{app}\RootDetector.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Run]
Filename: "{app}\RootDetector.exe"; Description: "Start Root Detector"; Flags: nowait postinstall skipifsilent; Check: WebView2Installed

[Code]
const
  WebView2Client = 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

var
  LifecycleHandle: Integer;
  LifecycleAcquired: Boolean;
  OldRuntime: String;
  RuntimeDir: String;

#ifdef Online
#include "Online.iss"
#endif

function OpenLifecycleFile(FileName: String; DesiredAccess, ShareMode: Cardinal;
  SecurityAttributes: Integer; CreationDisposition, FlagsAndAttributes: Cardinal;
  TemplateFile: Integer): Integer;
  external 'CreateFileW@kernel32.dll stdcall';

function CloseLifecycleHandle(Handle: Integer): Integer;
  external 'CloseHandle@kernel32.dll stdcall';

function WebView2Installed: Boolean;
var
  VersionString: String;
begin
  { Evergreen is registered under the 32-bit machine key or the current user. }
  Result := RegQueryStringValue(HKLM32, WebView2Client, 'pv', VersionString) and
    (VersionString <> '') and (VersionString <> '0.0.0.0');
  if not Result then
    Result := RegQueryStringValue(HKCU, WebView2Client, 'pv', VersionString) and
      (VersionString <> '') and (VersionString <> '0.0.0.0');
end;

function AcquireLifecycleLock: String;
var
  DataDirectory: String;
  ErrorCode: LongInt;
begin
  Result := '';
  if LifecycleAcquired then
    Exit;
  DataDirectory := ExpandConstant('{localappdata}\RootDetector');
  if not ForceDirectories(DataDirectory) then begin
    Result := 'Cannot access the Root Detector user-data directory. Check folder permissions and retry.';
    Exit;
  end;
  { Deny sharing for the same file the app keeps open throughout its lifetime.
    File sharing applies across Windows sessions, unlike the Local AppMutex.
    OPEN_ALWAYS preserves existing bytes; no models/settings/cache are changed. }
  LifecycleHandle := OpenLifecycleFile(DataDirectory + '\.instance.lock',
    $C0000000, 0, 0, 4, $80, 0);
  LifecycleAcquired := LifecycleHandle <> -1;
  if not LifecycleAcquired then begin
    ErrorCode := DLLGetLastError;
    Result := 'Root Detector user data is in use or unavailable. Close Root Detector in all Windows sessions and retry. ' +
      'If no copy is running, check access to the user-data folder. Windows error: ' + IntToStr(ErrorCode);
    Log(Result);
  end;
end;

procedure ReleaseLifecycleLock;
begin
  if LifecycleAcquired then begin
    CloseLifecycleHandle(LifecycleHandle);
    LifecycleAcquired := False;
  end;
end;

function InitializeSetup: Boolean;
var
  LockError: String;
begin
  LockError := AcquireLifecycleLock;
  Result := LockError = '';
  if not Result then
    SuppressibleMsgBox(LockError, mbError, MB_OK, IDOK);
end;

function Attributes(Path: String): Cardinal;
  external 'GetFileAttributesW@kernel32.dll stdcall';

procedure RetireRuntime;
var
  Backup, Parent: String;
begin
  RuntimeDir := ExpandConstant('{app}\main\torch\lib');
  Backup := RuntimeDir + '.previous';
  if DirExists(Backup) or DirExists(RuntimeDir + '.incomplete') then
    RaiseException('A previous runtime backup exists in main\torch. Keep that folder and check the previous installation before retrying.');
  Parent := RuntimeDir;
  while Length(Parent) >= Length(ExpandConstant('{app}')) do begin
    if DirExists(Parent) and ((Attributes(Parent) and $400) <> 0) then
      RaiseException('Choose an installation folder without linked runtime directories.');
    if ExtractFileDir(Parent) = Parent then Break;
    Parent := ExtractFileDir(Parent);
  end;
  if not DirExists(RuntimeDir) then Exit;
  if not FileExists(ExpandConstant('{app}\INSTALL-MODE.txt')) or
     not FileExists(ExpandConstant('{app}\RootDetector.exe')) then
    RaiseException('The existing runtime cannot be identified. Choose a separate program folder.');
  if not RenameFile(RuntimeDir, Backup) then
    RaiseException('Cannot move the current runtime. Close Root Detector and retry.');
  OldRuntime := Backup;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  { No installed runtime is moved until the entire download is verified. }
  if CurStep = ssInstall then RetireRuntime;
  { All install mutations are complete. Release before the optional
    postinstall launch on the Completed page. }
  if CurStep = ssPostInstall then begin
    if OldRuntime <> '' then begin
      { Only the flat, managed library folder. Never recurse into user folders. }
      if not DelTree(OldRuntime, True, True, False) then
        Log('Previous runtime could not be completely removed: ' + OldRuntime);
      OldRuntime := '';
    end;
#ifndef Online
    DeleteFile(ExpandConstant('{app}\ONLINE-MODE.txt'));
#endif
    ReleaseLifecycleLock;
    if not WebView2Installed then
      SuppressibleMsgBox(
        'The desktop window needs Microsoft Edge WebView2 Runtime. ' +
        'Install the Evergreen Runtime from Microsoft, or select ' +
        '"Root Detector (browser fallback)" from the Start menu.',
        mbInformation, MB_OK, IDOK);
  end;
end;

procedure DeinitializeSetup;
begin
  if OldRuntime <> '' then begin
    if DirExists(RuntimeDir) and not RemoveDir(RuntimeDir) then
      RenameFile(RuntimeDir, RuntimeDir + '.incomplete');
    if not RenameFile(OldRuntime, RuntimeDir) then
      Log('Runtime recovery needed. Retained the original at ' + OldRuntime);
  end;
  { Also releases after cancellation or failed installation. }
  ReleaseLifecycleLock;
end;

function InitializeUninstall: Boolean;
var
  LockError: String;
begin
  LockError := AcquireLifecycleLock;
  Result := LockError = '';
  if not Result then
    SuppressibleMsgBox(LockError, mbError, MB_OK, IDOK);
end;

procedure DeinitializeUninstall;
begin
  ReleaseLifecycleLock;
end;
