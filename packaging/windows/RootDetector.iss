; Per-user Windows package. User data in LOCALAPPDATA\RootDetector is retained
; on upgrade and uninstall. Compile with ISCC.exe after build.py --installer-payload.
#ifndef SourceDir
  #define SourceDir "..\..\builds\RootDetector-Windows-installer-payload"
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
OutputBaseFilename=RootDetector-Windows-Setup
Compression=lzma2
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
; AppMutex refuses upgrades while RootDetector is running. Replace only the
; packaged DLL set so obsolete CPU/CUDA files cannot survive an upgrade and
; conflict with the new runtime manifest. User models/cache are outside {app}.
Type: filesandordirs; Name: "{app}\main\torch\lib"

[Files]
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

procedure CurStepChanged(CurStep: TSetupStep);
begin
  { All install mutations are complete. Release before the optional
    postinstall launch on the Completed page. }
  if CurStep = ssPostInstall then begin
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
