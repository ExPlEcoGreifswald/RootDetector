# Dot-sourced only in the clean hosted Windows installer job. Uses the same
# offline backend, user profile and preservation assertions as full Setup.
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted') {
    throw 'This destructive lifecycle test requires a disposable GitHub-hosted runner.'
}
$onlineSetup = (Resolve-Path builds/RootDetector-Windows-Online-Setup.exe).Path
$lib = Join-Path $installed 'main\torch\lib'

function Invoke-OnlineSetup([string]$variant, [string]$test, [switch]$ExpectFailure) {
    $log = Join-Path $env:RUNNER_TEMP "component-$test.log"
    $argsList = @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',"/RUNTIME=$variant",('/LOG="' + $log + '"'))
    $argsList += ('/DIR="' + $installed + '"')
    $process = Start-Process -FilePath $onlineSetup -ArgumentList $argsList -Wait -PassThru
    if (($process.ExitCode -ne 0) -ne $ExpectFailure.IsPresent) {
        Get-Content $log -Tail 60
        throw "Unexpected Setup status for $test ($($process.ExitCode))."
    }
}

function Assert-Online([string]$variant) {
    if (-not (Test-Path (Join-Path $installed 'ONLINE-MODE.txt'))) { throw 'Online marker missing.' }
    if ((Test-Path "$lib.previous") -or (Test-Path "$lib.incomplete")) { throw 'Unexpected runtime backup.' }
    if (Get-ChildItem -LiteralPath $lib -Filter '*.lib') { throw 'Build-only libraries retained.' }
    $runtime = Get-Content (Join-Path $lib 'rootdetector-runtime.json') -Raw | ConvertFrom-Json
    if ($runtime.variant -ne $variant) { throw "Setup did not select $variant." }
    # Check program files directly. The preserved user cache could otherwise
    # hide missing or corrupt reference models during a later installation.
    $catalog = Get-Content builds/RootDetector-Windows-components.json -Raw | ConvertFrom-Json
    $references = @($catalog.models.PSObject.Properties)
    if ($references.Count -ne 5) { throw 'Expected five model archives in the build catalog.' }
    foreach ($item in $references) {
        $bundled = Join-Path $installed "models/$($item.Name)"
        if ((Get-FileHash -LiteralPath $bundled).Hash -ne $item.Value.sha256) {
            throw "Unexpected model archive: $bundled"
        }
    }
    $check = Start-Process -FilePath $desktopHost -ArgumentList '--check-package' -Wait -PassThru
    if ($check.ExitCode -ne 0) { throw "Desktop host check failed: $variant" }
    $server = Start-Process -FilePath $application -WorkingDirectory $env:TEMP -PassThru
    try {
        Wait-ForBackend $server
        Assert-Ready
    } finally {
        if (-not $server.HasExited) { Stop-Process -Id $server.Id -Force }
        $server.WaitForExit()
    }
}

function Assert-Uninstalled {
    foreach ($file in 'RootDetector.exe','main\main.exe','ONLINE-MODE.txt','INSTALL-MODE.txt','models\pretrained_models.txt') {
        if (Test-Path -LiteralPath (Join-Path $installed $file)) { throw "Uninstall retained $file." }
    }
    foreach ($folder in 'main\torch\lib','main\torch\lib.previous','main\torch\lib.incomplete','models') {
        $dir = Join-Path $installed $folder
        if ((Test-Path -LiteralPath $dir) -and (Get-ChildItem -LiteralPath $dir -File -Recurse)) {
            throw "Uninstall retained managed components under $dir."
        }
    }
    Assert-Preserved
}

# No network: update a CUDA installation on a CPU-only runner. This proves
# auto preserves an existing choice without probing the runner's GPU instead.
Invoke-OnlineSetup auto 'offline-reuse'
Assert-Online cu113
$manifest = Join-Path $lib 'rootdetector-runtime.json'
$before = (Get-FileHash $manifest).Hash
Invoke-OnlineSetup cpu 'offline-variant-switch' -ExpectFailure
if ((Get-FileHash $manifest).Hash -ne $before) { throw 'Unsuccessful switch changed the runtime.' }
Assert-Online cu113

# Repair a damaged *program* archive, not the user's cached model. A failed
# repair must leave the exact original bytes and previous runtime untouched.
$model = Get-ChildItem (Join-Path $installed 'models') -Filter '*.pt.zip' -Recurse | Select-Object -First 1
if (-not $model) { throw 'Missing bundled models.' }
$original = (Get-FileHash $model.FullName).Hash
[IO.File]::WriteAllText($model.FullName, 'corrupted test data')
Invoke-OnlineSetup auto 'offline-repair' -ExpectFailure
if ([IO.File]::ReadAllText($model.FullName) -ne 'corrupted test data' -or
    (Get-FileHash $manifest).Hash -ne $before) { throw 'Failed repair changed program files.' }
Assert-Preserved

$blocked = $env:HTTPS_PROXY
try {
    $env:HTTP_PROXY = $env:HTTPS_PROXY = $null
    Invoke-OnlineSetup cpu 'download-cpu-and-repair'
} finally {
    $env:HTTP_PROXY = $env:HTTPS_PROXY = $blocked
}
if ((Get-FileHash $model.FullName).Hash -ne $original) { throw 'Model repair failed.' }
if (Test-Path (Join-Path $lib 'torch_cuda.dll')) { throw 'CPU switch retained CUDA.' }
Assert-Online cpu
Invoke-OnlineSetup auto 'offline-cpu-reuse'
Assert-Online cpu

function Test-FreshOnlineSetup {
    # Also exercise a new folder (with spaces) after removing the previous
    # program. Setup must not rely on any previously installed program files.
    $installed = Join-Path $env:RUNNER_TEMP 'Root Detector Fresh'
    if (Test-Path $installed) { throw 'Expected a new installation directory.' }
    $lib = Join-Path $installed 'main\torch\lib'
    $application = Join-Path $installed 'main\main.exe'
    $desktopHost = Join-Path $installed 'RootDetector.exe'
    Invoke-OnlineSetup cpu 'offline-cold' -ExpectFailure
    if (Test-Path $desktopHost) { throw 'Failed Setup installed a partial program.' }
    try {
        $env:HTTP_PROXY = $env:HTTPS_PROXY = $null
        Invoke-OnlineSetup cpu 'online-cold'
    } finally {
        $env:HTTP_PROXY = $env:HTTPS_PROXY = $blocked
    }
    Assert-Online cpu
    $uninstaller = Get-ChildItem -LiteralPath $installed -Filter 'unins*.exe' | Select-Object -First 1
    $result = Start-Process $uninstaller.FullName -ArgumentList '/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART' -Wait -PassThru
    if ($result.ExitCode -ne 0) { throw 'Online uninstall failed.' }
    Assert-Uninstalled
}
