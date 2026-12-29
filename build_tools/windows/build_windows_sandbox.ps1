[CmdletBinding()]
param([string]$OutputDir, [switch]$Development)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
if (-not $OutputDir) {
    $folder = if ($Development) { 'sandbox-run' } else { 'sandbox' }
    $OutputDir = Join-Path $projectRoot "build\windows\$folder"
}
$null = New-Item -ItemType Directory -Path $OutputDir -Force
$OutputDir = (Resolve-Path -LiteralPath $OutputDir).Path
$lock = $null
try {
    if ($Development) {
        # Serialize simultaneous double-clicks, then recheck the finished binary.
        $deadline = [DateTime]::UtcNow.AddSeconds(60)
        while (-not $lock) {
            try {
                $lock = [IO.File]::Open((Join-Path $OutputDir 'build.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
            } catch [IO.IOException] {
                if ([DateTime]::UtcNow -ge $deadline) { throw }
                Start-Sleep -Milliseconds 150
            }
        }
        $launcher = Join-Path $OutputDir 'APEPDFSandbox.exe'
        $stamp = Join-Path $OutputDir 'host.sha256'
        $inputs = @($PSCommandPath, (Join-Path $projectRoot 'native\windows_sandbox\host.cpp'),
                    (Join-Path $projectRoot 'native\windows_sandbox\sandbox.h'))
        $fingerprint = (Get-FileHash -LiteralPath $inputs -Algorithm SHA256).Hash -join ','
        if ((Test-Path -LiteralPath $launcher -PathType Leaf) -and (Test-Path -LiteralPath $stamp -PathType Leaf)) {
            $binaryHash = (Get-FileHash -LiteralPath $launcher -Algorithm SHA256).Hash
            if (([string](Get-Content -LiteralPath $stamp -Raw)).Trim() -ceq "$fingerprint,$binaryHash") { return }
        }
    }
    $vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
    $vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    & (Join-Path $vs 'Common7\Tools\Launch-VsDevShell.ps1') -Arch amd64 -HostArch amd64 -SkipAutomaticLocation
    Push-Location -LiteralPath $OutputDir
    try {
        $output = if ($Development) { 'APEPDFSandbox.next.exe' } else { 'APEPDFSandbox.exe' }
        & cl.exe /nologo /std:c++17 /utf-8 /EHsc /W4 /WX /O2 /MT /guard:cf /DUNICODE /D_UNICODE (Join-Path $projectRoot 'native\windows_sandbox\host.cpp') /link "/OUT:$output" advapi32.lib userenv.lib ole32.lib shell32.lib uuid.lib /DYNAMICBASE /NXCOMPAT /GUARD:CF
        if ($LASTEXITCODE -ne 0) { throw 'Sandbox host compilation failed.' }
        if ($Development) {
            $candidate = Join-Path $OutputDir $output
            $binaryHash = (Get-FileHash -LiteralPath $candidate -Algorithm SHA256).Hash
            try {
                if (Test-Path -LiteralPath $launcher) {
                    [IO.File]::Replace($candidate, $launcher, [System.Management.Automation.Language.NullString]::Value)
                } else {
                    [IO.File]::Move($candidate, $launcher)
                }
            } catch {
                throw "Impossibile aggiornare la sandbox. Chiudi le sessioni avviate dal BAT e riprova. $($_.Exception.Message)"
            }
            Set-Content -LiteralPath $stamp -Value "$fingerprint,$binaryHash" -Encoding ASCII
            return
        }
        & cl.exe /nologo /std:c++17 /utf-8 /EHsc /W4 /WX /O2 /MT /guard:cf /DUNICODE /D_UNICODE (Join-Path $projectRoot 'native\windows_sandbox\probe.cpp') /link /OUT:APEPDFSandboxProbe.exe ws2_32.lib /DYNAMICBASE /NXCOMPAT /GUARD:CF
        if ($LASTEXITCODE -ne 0) { throw 'Sandbox probe compilation failed.' }
        & cl.exe /nologo /std:c++17 /utf-8 /EHsc /W4 /WX /O2 /MT /guard:cf /DUNICODE /D_UNICODE (Join-Path $projectRoot 'native\windows_sandbox\boundary_probe.cpp') /link /OUT:APEPDFSandboxBoundaryProbe.exe ws2_32.lib advapi32.lib userenv.lib ole32.lib shell32.lib uuid.lib /DYNAMICBASE /NXCOMPAT /GUARD:CF
        if ($LASTEXITCODE -ne 0) { throw 'Sandbox boundary probe compilation failed.' }
    } finally { Pop-Location }
} finally {
    if ($lock) { $lock.Dispose() }
}
