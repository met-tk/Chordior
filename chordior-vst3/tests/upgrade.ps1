# Optional regression check. Supply the original 1.4.0 setup from outside dist
# after cleaning a release. Never starts an installer or uses a real VST folder.
param([string] $PreviousSetup)
$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$artifacts = Join-Path $project 'dist'
$scratch = [IO.Directory]::CreateDirectory((Join-Path $project 'build\manager')).FullName
$root = Join-Path $scratch ([guid]::NewGuid().ToString('N'))
$destination = Join-Path $root 'VST3\Chordior Monitor.vst3'
if (Test-Path -LiteralPath $root) { throw 'Upgrade sandbox already exists' }
if (!$PreviousSetup) { $PreviousSetup = Join-Path $artifacts 'Chordior-Monitor-VST3-Setup-1.4.0-x64.exe' }
$legacyHash = '07433a8fd2acb6ab9789722c4f132bb1266690c017f9ddb59e5455cc1ca92295'
$retiredId = '6BC54C9175304038A32E32AF94361D39'
$resources = Join-Path $destination 'Contents\Resources'
$marker = Join-Path $resources 'ChordiorMonitor.files'
$info = Join-Path $resources 'moduleinfo.json'
$snapshot = Join-Path $resources "Snapshots\$($retiredId)_snapshot_1.5x.png"

function New-TestManager([string] $version) {
    $exe = Join-Path $artifacts "Chordior-Monitor-VST3-Setup-$version-x64.exe"
    $zip = Join-Path $artifacts "Chordior-Monitor-$version-VST3-only-Windows-x64.zip"
    if ($version -eq '1.4.0') {
        $exe = (Resolve-Path -LiteralPath $PreviousSetup).Path
        if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $legacyHash) {
            throw 'Expected the original 1.4.0 VST3 setup'
        }
        $zip = $null
    } else {
      foreach ($path in $exe, $zip) {
        $expected = ((Get-Content -LiteralPath "$path.sha256" -Raw) -split '\s+')[0]
        if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $expected) {
            throw "Release checksum mismatch for $path"
        }
      }
    }
    $assembly = [Reflection.Assembly]::Load([IO.File]::ReadAllBytes($exe))
    $payload = $assembly.GetManifestResourceStream('Payload.zip')
    try {
        if ($zip -and (Get-FileHash -InputStream $payload -Algorithm SHA256).Hash -ne
                (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash) {
            throw "Installer payload differs from the published ZIP for $version"
        }
    } finally { $payload.Dispose() }
    $type = $assembly.GetType('Chordior.Deployment.DeploymentEngine', $true)
    $flags = [Reflection.BindingFlags]::NonPublic -bor [Reflection.BindingFlags]::Instance
    $ctor = $type.GetConstructor($flags, $null, [Type[]]@([string]), $null)
    $engine = $ctor.Invoke([object[]]@([string]$root))
    if ($engine.IsShared -or $engine.CanSwitch -or $engine.Version -ne $version -or
            [IO.Path]::GetFullPath($engine.Destination) -ne $destination) {
        throw 'Refusing deployment outside the injected project sandbox'
    }
    return $engine
}

$previous = New-TestManager '1.4.0'
$next = New-TestManager '1.5.0'
$published = Join-Path $artifacts 'Chordior Monitor.vst3'
$reference = Get-ChildItem -LiteralPath $published -File -Recurse
foreach ($mode in 'managed', 'manual') {
    $previous.Install($null)
    if (!(Test-Path -LiteralPath $snapshot) -or !(Get-Content -LiteralPath $info -Raw).Contains($retiredId)) {
        throw 'Old setup did not contain the insert and its preview'
    }
    if ($mode -eq 'manual') { Remove-Item -LiteralPath $marker }
    $status = $next.GetStatus()
    if (!$status.CanManage -or $status.CurrentVersion -ne '1.4.0' -or $status.SameVersion -or !$status.HasLegacyInsert) {
        throw "Old installation was not detected. $($status.Message)"
    }
    $next.Install($null)
    $status = $next.GetStatus()
    if (!$status.SameVersion -or $status.HasLegacyInsert -or !$previous.GetStatus().IsNewer -or
        (Test-Path -LiteralPath $snapshot) -or (Get-Content -LiteralPath $info -Raw).Contains($retiredId) -or
        !(Test-Path -LiteralPath $marker) -or (Get-Content -LiteralPath $marker -Raw).Contains($retiredId)) {
        throw 'Upgrade did not retire the insert, refresh the receipt or prevent a downgrade'
    }
    $files = Get-ChildItem -LiteralPath $destination -File -Recurse
    if ($files.Count -ne $reference.Count + 1) { throw 'Unexpected file count after update' }
    foreach ($file in $reference) {
        $relative = $file.FullName.Substring($published.Length + 1)
        $installed = Join-Path $destination $relative
        if ((Get-FileHash -LiteralPath $installed).Hash -ne (Get-FileHash -LiteralPath $file.FullName).Hash) {
            throw "Installed payload mismatch for $relative"
        }
    }
    $next.Uninstall($null)
    if ((Test-Path -LiteralPath $destination) -or $next.GetStatus().Installed) {
        throw 'The isolated uninstall left a bundle behind'
    }
    Write-Output "$mode 1.4.0 to 1.5.0 upgrade, $($reference.Count) file hashes, FX removal and isolated uninstall passed."
}
[IO.Directory]::Delete((Join-Path $root 'VST3'), $false)
[IO.Directory]::Delete($root, $false)
