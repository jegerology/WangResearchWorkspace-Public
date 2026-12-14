param([string] $Exe, [string] $SyntheticBackup, [Parameter(Mandatory=$true)][string] $ResultPath)
$ErrorActionPreference = "Stop"
$report = [ordered]@{
    os = [Environment]::OSVersion.VersionString
    session_id = (Get-Process -Id $PID).SessionId
    user_interactive = [Environment]::UserInteractive
    python_on_path = [bool](Get-Command python -ErrorAction SilentlyContinue)
    python_free_clean_machine = "requires separate offline VM evidence"
    usable_input_desktop = $false
    webview2_runtime = @()
    result = "probe_pending"
    attempted_frozen_gui = $false
}
$registries = @(
  "HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\*",
  "HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\*",
  "HKCU:\SOFTWARE\Microsoft\EdgeUpdate\Clients\*"
)
$report.webview2_runtime = @(Get-ItemProperty -Path $registries -ErrorAction SilentlyContinue |
  Where-Object { $_.name -match 'WebView2' -and $_.pv -and $_.pv -ne '0.0.0.0' } |
  ForEach-Object { [string] $_.pv } | Sort-Object -Unique)
if ($report.session_id -gt 0 -and $report.user_interactive) {
    try {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class WjInputDesktop {
    [DllImport("user32.dll", SetLastError=true)]
    public static extern IntPtr OpenInputDesktop(uint flags, bool inherit, uint desiredAccess);
    [DllImport("user32.dll")]
    public static extern bool CloseDesktop(IntPtr handle);
    [DllImport("user32.dll")]
    public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")]
    public static extern bool IsHungAppWindow(IntPtr hWnd);
    [DllImport("user32.dll")]
    public static extern uint GetDpiForWindow(IntPtr hWnd);
}
'@
        $desktop = [WjInputDesktop]::OpenInputDesktop(0, $false, 1)
        if ($desktop -ne [IntPtr]::Zero) {
            $report.usable_input_desktop = $true
            $null = [WjInputDesktop]::CloseDesktop($desktop)
        }
    } catch {
        $report.desktop_probe_error = $_.Exception.Message
    }
}
function Save-Report {
    $report | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 -LiteralPath $ResultPath
    $report | ConvertTo-Json -Depth 4
}
if (!$report.usable_input_desktop -or $report.webview2_runtime.Count -eq 0) {
    $report.result = "skipped_no_verified_interactive_desktop_or_webview2"
    Save-Report
    return
}
if (!$Exe) {
    $report.result = "eligible_baseline_only"
    Save-Report
    return
}

$exePath = (Resolve-Path -LiteralPath $Exe).Path
$fixture = Join-Path ([IO.Path]::GetTempPath()) ("WJ 桌面验收 " + [Guid]::NewGuid().ToString("N"))
$previousAppData = $env:LOCALAPPDATA
$previousPath = $env:PATH
$isolatedVariables = @('PYTHONHOME','PYTHONPATH','PYTHONSTARTUP','PYTHONUSERBASE','PYTHONEXECUTABLE','WEBVIEW2_USER_DATA_FOLDER','USERPROFILE','HOME','APPDATA')
$priorEnv = @{}
foreach ($key in $isolatedVariables) { $priorEnv[$key] = [Environment]::GetEnvironmentVariable($key,'Process') }
$app = $null
try {
    New-Item -ItemType Directory -Path $fixture | Out-Null
    # Only the disposable fixture is selected. The EXE gets no CLI switches.
    $env:LOCALAPPDATA = Join-Path $fixture "appdata"
    $storePath = Join-Path $fixture "中文 合成工作区"
    $backup = (Resolve-Path -LiteralPath $SyntheticBackup).Path
    $report.synthetic_backup_sha256 = (Get-FileHash -LiteralPath $backup -Algorithm SHA256).Hash
    # Launch only this synthetic process with a private WebView2 cache and
    # a fresh empty PATH directory. No registry writes or debugger.
    $isolatedToolPath = Join-Path $fixture 'empty-program-path'
    New-Item -ItemType Directory -Path $isolatedToolPath | Out-Null
    $env:PATH = $isolatedToolPath
    foreach ($key in $isolatedVariables) { [Environment]::SetEnvironmentVariable($key,$null,'Process') }
    $report.isolated_launch_path_entry_count = 1
    $report.isolated_launch_path_is_empty = @(Get-ChildItem -LiteralPath $isolatedToolPath -Force).Count -eq 0
    if (!$report.isolated_launch_path_is_empty) { throw "Synthetic frozen launch PATH directory was not empty." }
    $env:USERPROFILE = $fixture
    $env:HOME = $fixture
    $env:APPDATA = Join-Path $fixture 'roaming'
    $env:WEBVIEW2_USER_DATA_FOLDER = Join-Path $fixture 'webview-profile'
    try {
        # Run both headless checks using only bundled dependencies, then open
        # the recovered workspace through the normal no-argument GUI entry point.
        foreach ($arguments in @('--self-test', ('--restore "{0}" --data-dir "{1}"' -f $backup, $storePath))) {
            $child = Start-Process -FilePath $exePath -WorkingDirectory $fixture -ArgumentList $arguments -PassThru
            if (!$child.WaitForExit(120000)) {
                $child.Kill()
                $child.WaitForExit()
                throw "Synthetic frozen check timed out."
            }
            if ($child.ExitCode -ne 0) { throw "Synthetic frozen check failed with exit $($child.ExitCode)." }
        }
        $digest = "d2b224f532a94f565b12548f9611986c1f11415a5d2796db64e5a1799521cab7"
        $original = Join-Path $storePath "library/notes/$digest"
        if ((Get-FileHash -LiteralPath $original -Algorithm SHA256).Hash -ne $digest) { throw "Restored original differs." }
        if ((Get-FileHash -LiteralPath $backup -Algorithm SHA256).Hash -ne $report.synthetic_backup_sha256) {
            throw "Restore modified the synthetic backup."
        }
        $report.restored_original_sha256 = $digest
        $meta = Get-Content -LiteralPath (Join-Path $storePath 'settings/workspace.json') -Encoding utf8 -Raw | ConvertFrom-Json
        if (!$meta.id) { throw "No restored workspace identity." }
        $config = Join-Path $env:LOCALAPPDATA 'WangResearchWorkspace'
        New-Item -ItemType Directory -Path $config -Force | Out-Null
        $location = @{dir=$storePath; id=$meta.id} | ConvertTo-Json
        [IO.File]::WriteAllText((Join-Path $config 'location.json'), $location, [Text.UTF8Encoding]::new($false))
        # Capture only the isolated profile and empty PATH for the no-args restart.
        $restart = [Diagnostics.ProcessStartInfo]::new($exePath)
        $restart.UseShellExecute = $false
        $restart.WorkingDirectory = Split-Path $exePath -Parent
        $null = $restart.Environment.Count
        $app = Start-Process -FilePath $exePath -WorkingDirectory (Split-Path $exePath -Parent) -PassThru
        $report.attempted_frozen_gui = $true
    } finally {
        $env:PATH = $previousPath
        foreach ($key in $isolatedVariables) { [Environment]::SetEnvironmentVariable($key,$priorEnv[$key],'Process') }
    }
    foreach ($phase in 'edit','readback') {
    if ($phase -eq 'readback') {
        $app = [Diagnostics.Process]::Start($restart)
    }
    $report.webview2_child_process = $false
    $deadline = [DateTime]::UtcNow.AddSeconds(45)
    $target = "Wang " + [char]0xB7 + " Research Workspace"
    do {
        Start-Sleep -Milliseconds 350
        $app.Refresh()
        if ($app.HasExited) { throw "Wang.exe closed before a live native window was verified." }
        $title = $app.MainWindowTitle
        $hWnd = $app.MainWindowHandle
        if ($title -match '本地工作台') { throw "Browser fallback detected; this does not count as native WebView2." }
        if ($title -eq $target -and $hWnd -ne [IntPtr]::Zero -and [WjInputDesktop]::IsWindowVisible($hWnd) -and ![WjInputDesktop]::IsHungAppWindow($hWnd)) {
            $processes = @(Get-CimInstance -Query 'SELECT ProcessId, ParentProcessId, Name FROM Win32_Process' -ErrorAction Stop)
            $descendants = [System.Collections.Generic.HashSet[int]]::new()
            $null = $descendants.Add($app.Id)
            do {
                $before = $descendants.Count
                foreach ($p in $processes) {
                    if ($descendants.Contains([int]$p.ParentProcessId)) { $null = $descendants.Add([int]$p.ProcessId) }
                }
            } while ($descendants.Count -gt $before)
            $report.webview2_child_process = [bool]($processes | Where-Object {
                $_.Name -ieq 'msedgewebview2.exe' -and $descendants.Contains([int]$_.ProcessId)
            })
            if ($report.webview2_child_process) { break }
        }
    } while ([DateTime]::UtcNow -lt $deadline)
    if (!$report.webview2_child_process) { throw "Native titled window with a WebView2 descendant was not verified." }
    $report.window_title = $title
    $pythonModule = @(Get-Process -Id $app.Id -Module | Where-Object { $_.ModuleName -ieq 'python311.dll' })
    $expectedPython = Join-Path (Split-Path $exePath -Parent) '_internal\python311.dll'
    $report.loaded_bundled_python311 = $pythonModule.Count -eq 1 -and $pythonModule[0].FileName -ieq $expectedPython
    if (!$report.loaded_bundled_python311) { throw "Frozen native process did not prove python311.dll loaded from the extracted bundle." }
    $report[$phase + '_dpi'] = [WjInputDesktop]::GetDpiForWindow($app.MainWindowHandle)
    $result = & (Join-Path $PSScriptRoot 'windows_uia_smoke.ps1') -WindowHandle $app.MainWindowHandle -Evidence $report -ReadBack:($phase -eq 'readback')
    if (@($result).Count -ne 1) { throw 'Ambiguous UIA result' }
    if ($phase -eq 'edit') { $report.native_uia_interactions = $result }
    else { $report.restart_readback = $result }
    if (!$app.CloseMainWindow() -or !$app.WaitForExit(18000) -or $app.ExitCode -ne 0) {
        throw "The no-args native window did not close cleanly."
    }
    if ($report.native_uia_interactions -ne 'pass') { break }
    }
    if ($report.native_uia_interactions -eq 'pass' -and $report.restart_readback -eq 'restart_readback_pass') {
        $report.result = "frozen_no_args_native_webview2_window_and_uia_pass"
    } else {
        $report.result = "native_window_verified_uia_not_verified"
        Write-Warning "WebView2 launched but native editing and saving remain unverified."
    }
} catch {
    $report.result = "frozen_no_args_gui_not_verified"
    $report.error = $_.Exception.Message
    throw
} finally {
    if ($app -and !$app.HasExited) { $app.Kill(); $app.WaitForExit() }
    $env:LOCALAPPDATA = $previousAppData
    $env:PATH = $previousPath
    foreach ($key in $isolatedVariables) { [Environment]::SetEnvironmentVariable($key,$priorEnv[$key],'Process') }
    # Preserve the primary result before cleanup. A synthetic WebView2 profile
    # can outlive its app process briefly; never kill unrelated Edge processes.
    Save-Report
    $privateProfile = Join-Path $fixture 'webview-profile'
    if (Test-Path -LiteralPath $privateProfile) {
        try {
            $owners = @(Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'" -ErrorAction Stop |
                Where-Object { $_.SessionId -eq $report.session_id -and $_.CommandLine -and $_.CommandLine.Contains($privateProfile) })
            foreach ($proc in $owners) {
                Stop-Process -Id $proc.ProcessId -ErrorAction SilentlyContinue
            }
        } catch {
            Write-Warning "Synthetic WebView2 cleanup discovery failed."
        }
    }
    $removed = !(Test-Path -LiteralPath $fixture)
    for ($n=0; !$removed -and $n -lt 20; $n++) {
        try {
            Remove-Item -LiteralPath $fixture -Recurse -Force -ErrorAction Stop
            $removed = $true
        } catch {
            $removed = !(Test-Path -LiteralPath $fixture)
            if (!$removed) { Start-Sleep -Milliseconds 300 }
        }
    }
    $report.synthetic_profile_cleaned = $removed
    Save-Report
    if (!$removed) { throw "Synthetic profile cleanup remained blocked; original GUI result is retained above." }
}
