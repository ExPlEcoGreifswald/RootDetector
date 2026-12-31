  { Setup embeds both the verifier and its catalog. }
  RuntimePage: TInputOptionWizardPage;
  ComponentProgress: TOutputMarqueeProgressWizardPage;
  RequestedRuntime: String;
  SuggestedFor: String;
  ToolsReady: Boolean;

function RunComponentHelper(const Arguments: String; var Status: Integer): Boolean;
begin
  Result := Exec(ExpandConstant('{tmp}\rdtools\RootDetectorComponents.exe'),
    Arguments, ExpandConstant('{tmp}\rdtools'), SW_HIDE, ewWaitUntilTerminated, Status);
end;

procedure InitializeWizard;
begin
  RequestedRuntime := Lowercase(ExpandConstant('{param:RUNTIME|auto}'));
  RuntimePage := CreateInputOptionPage(wpSelectDir, 'Processing hardware',
    'Choose the processing libraries for this computer.',
    'Setup reuses compatible libraries and the five reference models when their checksums match. ' +
    'Missing or changed components require internet access. This can take several minutes.' + #13#10#13#10 +
    'Use the full offline installer if you do not have a reliable connection.',
    True, False);
#ifdef CpuMiB
  RuntimePage.Add('CPU only (up to {#CpuMiB} MiB extra)');
  RuntimePage.Add('NVIDIA GPU and CPU (up to {#CudaMiB} MiB extra)');
#else
  RuntimePage.Add('CPU only (smaller download)');
  RuntimePage.Add('NVIDIA GPU and CPU (larger download)');
#endif
  ComponentProgress := CreateOutputMarqueeProgressPage(
    'Preparing Root Detector', 'Checking local components before updating program files.');
end;

procedure LoadComponentTools;
begin
  if ToolsReady then Exit;
  ExtractTemporaryFiles('{tmp}\rdtools\*');
  ToolsReady := True;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  Status: Integer;
begin
  if (CurPageID <> RuntimePage.ID) or WizardSilent or (SuggestedFor = WizardDirValue) then Exit;
  LoadComponentTools;
  if RequestedRuntime = 'auto' then begin
    if not RunComponentHelper('detect --installed "' + WizardDirValue + '"', Status) or
       ((Status <> 0) and (Status <> 10)) then
      RaiseException('Could not determine the current runtime. Use the full offline installer.');
    if Status = 10 then
      RuntimePage.SelectedValueIndex := 1
    else
      RuntimePage.SelectedValueIndex := 0;
  end else if RequestedRuntime = 'cu113' then
    RuntimePage.SelectedValueIndex := 1
  else
    RuntimePage.SelectedValueIndex := 0;
  SuggestedFor := WizardDirValue;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  VariantName, Arguments, ErrorFile: String;
  MessageText: AnsiString;
  Status: Integer;
begin
  Result := 'Choose /RUNTIME=auto, /RUNTIME=cpu or /RUNTIME=cu113.';
  if (RequestedRuntime <> 'auto') and (RequestedRuntime <> 'cpu') and
     (RequestedRuntime <> 'cu113') then Exit;
  VariantName := RequestedRuntime;
  if not WizardSilent then begin
    if RuntimePage.SelectedValueIndex = 1 then
      VariantName := 'cu113'
    else
      VariantName := 'cpu';
  end;
  LoadComponentTools;
  ErrorFile := ExpandConstant('{tmp}\component-error.txt');
  Arguments := 'prepare --manifest "' + ExpandConstant('{tmp}\rdtools\components.json') +
    '" --installed "' + ExpandConstant('{app}') + '" --stage "' +
    ExpandConstant('{tmp}\components') + '" --variant ' + VariantName +
    ' --error-file "' + ErrorFile + '"';
  ComponentProgress.SetText('Verifying the runtime and reference models. ' +
    'Downloading only missing or changed components. Please keep Setup open.', '');
  ComponentProgress.Show;
  try
    ComponentProgress.Animate;
    DeleteFile(ErrorFile);
    Result := 'Could not prepare components. Retry or use the full offline installer.';
    if not RunComponentHelper(Arguments, Status) then Exit;
    if (Status = 21) and not WizardSilent then begin
      Result := 'The reference model change was not confirmed. The installation was not changed.';
      if MsgBox('This update changes the reference models. Results may differ. ' +
        'Keep a copy of the previous installer and results. Install the new model set?',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2) <> IDYES then Exit;
      DeleteFile(ErrorFile);
      Result := 'Could not prepare the new reference models.';
      if not RunComponentHelper(Arguments + ' --model-changes-approved', Status) then Exit;
    end;
    if (Status = 0) and FileExists(ExpandConstant('{tmp}\components\main\torch\lib\rootdetector-runtime.json')) then
      Result := ''
    else if LoadStringFromFile(ErrorFile, MessageText) then
      Result := 'No program files changed. ' + UTF8Decode(MessageText);
  finally
    ComponentProgress.Hide;
    if Result <> '' then Log(Result);
  end;
end;
