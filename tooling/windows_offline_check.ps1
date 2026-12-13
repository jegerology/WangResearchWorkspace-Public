# Run with PowerShell 7 in a disposable, disconnected Windows x64 cloud VM.
# Supply both trusted SHA256 values from the build summary. This script never
# installs software, changes network settings or opens an existing workspace.
param(
    [Parameter(Mandatory=$true)][string] $Candidate,
    [Parameter(Mandatory=$true)][ValidatePattern('^[a-fA-F0-9]{64}$')][string] $CandidateSHA256,
    [Parameter(Mandatory=$true)][string] $SyntheticBackup,
    [Parameter(Mandatory=$true)][ValidatePattern('^[a-fA-F0-9]{64}$')][string] $FixtureSHA256,
    [Parameter(Mandatory=$true)][string] $ResultPath
)
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or ![Environment]::Is64BitOperatingSystem) { throw 'Requires native Windows x64.' }
if (Test-Path -LiteralPath $ResultPath) { throw 'Use a new evidence path.' }
$work = Join-Path ([IO.Path]::GetTempPath()) ("WJ 离线 验收 " + [Guid]::NewGuid().ToString("N"))
$probe = Join-Path $work 'desktop.json'
$report = [ordered]@{
    result = 'failed'
    os = [Environment]::OSVersion.VersionString
    python_evidence = 'not_checked'
    offline_samples = 0
}
function Assert-Disconnected {
    $up = @([Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() |
        Where-Object { $_.NetworkInterfaceType -ne 'Loopback' -and $_.OperationalStatus -eq 'Up' })
    if ($up.Count) { throw 'Use a VM with all non-loopback network adapters disconnected.' }
    $report.offline_samples++
}
try {
    New-Item -ItemType Directory -Path $work | Out-Null
    Assert-Disconnected
    $commands = @(Get-Command -Name 'python.exe','python3.exe','pythonw.exe','py.exe','conda.exe' -CommandType Application -ErrorAction SilentlyContinue)
    $keys = @('HKCU:\SOFTWARE\Python','HKLM:\SOFTWARE\Python','HKLM:\SOFTWARE\WOW6432Node\Python')
    $registered = @($keys | Where-Object { Test-Path -LiteralPath $_ })
    if ($commands.Count -or $registered.Count) { throw 'Python command or registration found. Use a clean VM.' }
    $report.python_evidence = 'no_python_command_or_registration_detected'
    $report.candidate_sha256 = (Get-FileHash -LiteralPath $Candidate -Algorithm SHA256).Hash
    $report.fixture_sha256 = (Get-FileHash -LiteralPath $SyntheticBackup -Algorithm SHA256).Hash
    if ($report.candidate_sha256 -ne $CandidateSHA256 -or $report.fixture_sha256 -ne $FixtureSHA256) {
        throw 'Input SHA256 mismatch.'
    }
    Expand-Archive -LiteralPath $Candidate -DestinationPath $work
    $exe = Join-Path $work 'Wang/Wang.exe'
    $report.exe_sha256 = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
    Assert-Disconnected
    & (Join-Path $PSScriptRoot 'windows_desktop_probe.ps1') -Exe $exe -SyntheticBackup $SyntheticBackup -ResultPath $probe
    Assert-Disconnected
    $evidence = Get-Content -LiteralPath $probe -Raw | ConvertFrom-Json
    if ($evidence.result -ne 'frozen_no_args_native_webview2_window_and_uia_pass' -or
        !$evidence.loaded_bundled_python311 -or !$evidence.synthetic_profile_cleaned -or
        $evidence.synthetic_backup_sha256 -ne $FixtureSHA256) {
        throw 'Missing native desktop, UIA, runtime, fixture or cleanup evidence.'
    }
    $report.result = 'offline_synthetic_probe_pass'
} catch {
    $report.error = $_.Exception.Message
    throw
} finally {
    if (Test-Path -LiteralPath $probe) { $report.desktop = Get-Content -LiteralPath $probe -Raw | ConvertFrom-Json }
    $report | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $ResultPath -Encoding utf8
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
}
