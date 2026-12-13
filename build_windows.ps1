$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
function Invoke-Checked {
    param([string] $Stage, [scriptblock] $Command)
    Write-Output "Starting $Stage"
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$Stage failed with exit $LASTEXITCODE" }
}
$sourceCommit = (git rev-parse HEAD | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or $sourceCommit -notmatch '^[0-9a-f]{40}$') { throw "Cannot identify exact build source commit" }
if ($env:WJ_PULL_REQUEST_HEAD -and $env:WJ_PULL_REQUEST_HEAD -ne $sourceCommit) { throw "Checkout differs from requested PR head" }
if (Test-Path -LiteralPath 'Library') { throw "Use a clean checkout without a seed Library" }
# HEAD alone does not bind a package to source bytes; reject index and worktree
# modifications as well as untracked/ignored files before invoking any tool.
$gitStatus = @(git status --porcelain=v1 --untracked-files=all --ignored)
if ($LASTEXITCODE -ne 0 -or $gitStatus.Count -ne 0) {
    throw "Dirty checkout: release build requires a clean, isolated worktree"
}
$env:PYTHONPATH = $null
$env:PYTHONHOME = $null
$env:PYTHONDONTWRITEBYTECODE = "1"
Invoke-Checked "build interpreter" {
    python -c "import sys,sysconfig; sys.exit(0 if sys.version_info[:3]==(3,11,9) and sysconfig.get_platform()=='win-amd64' else 'Expected CPython 3.11.9 Windows x64')"
}
# proxy_tools is source-only; its build tools are explicitly pinned.
Invoke-Checked "build-tool install" { python -m pip install --disable-pip-version-check --only-binary ':all:' --require-hashes -r tooling/requirements-windows-bootstrap.txt }
Invoke-Checked "dependency install" {
    python -m pip install --disable-pip-version-check --require-hashes --no-build-isolation --only-binary ':all:' --no-binary proxy_tools -r tooling/requirements-windows-bootstrap.txt -r requirements-build.txt
}
Invoke-Checked "dependency check" { python -m pip check }
New-Item -ItemType Directory -Path dist -ErrorAction Stop | Out-Null
Invoke-Checked "dependency advisory gate" { python -m tooling.dependency_gate dist/dependency-audit.json }
Invoke-Checked "offline component inventory" { python -m tooling.component_inventory --output dist/component-inventory.json }
Invoke-Checked "tests" { python -m unittest discover -s tests -v }
Invoke-Checked "source smoke" { python app.py --self-test }
# Explicit app resource allowlist: never collect Library or program-adjacent files.
# Never collect a stale dist tree. PyInstaller --clean cleans its work cache,
# but not necessarily an already populated output directory.
foreach ($outputPath in @("dist/Wang", "build/Wang")) {
    if (Test-Path -LiteralPath $outputPath) { throw "Unexpected preexisting output: $outputPath" }
}
function Assert-TrackedSource {
    $now = (git rev-parse HEAD | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $now -ne $sourceCommit) { throw "Build source HEAD changed" }
    git diff --quiet HEAD --
    if ($LASTEXITCODE -ne 0) { throw "Tracked source changed" }
    git diff --cached --quiet HEAD --
    if ($LASTEXITCODE -ne 0) { throw "Git index changed" }
}
Assert-TrackedSource
Invoke-Checked "generate pinned Windows spec" {
    python -m PyInstaller.utils.cliutils.makespec --noupx --onedir --windowed --name Wang `
        --add-data "assets/app.js;assets" --add-data "assets/index.html;assets" --add-data "assets/style.css;assets" `
        --add-data "assets/recovery.html;assets" --add-data "assets/recovery.js;assets" --add-data "assets/recovery.css;assets" `
        --add-data "assets/literature.html;assets" --add-data "assets/literature.js;assets" --add-data "assets/literature.css;assets" `
        --add-data "assets/context-assistant.js;assets" --add-data "assets/context-assistant.css;assets" `
        --add-data "assets/ui-preferences.js;assets" --add-data "assets/ui-preferences.css;assets" --add-data "assets/zotero-local.js;assets" `
        --add-data "assets/wj-attachment-input.js;assets" --add-data "assets/wj-attachment-input.css;assets" `
        --collect-all webview --collect-all pypdf --collect-all pypdfium2 --collect-all pypdfium2_raw app.py
}
Invoke-Checked "set Windows system UCRT policy before COLLECT" {
    python -m tooling.windows_system_crt Wang.spec
}
Invoke-Checked "build" {
    python -m PyInstaller --noconfirm --clean Wang.spec
}
Assert-TrackedSource
# Derive the expected members from the pinned PyInstaller COLLECT table, not
# from a directory scan. Record diagnostics; do not publish an unreviewed binary.
Copy-Item -LiteralPath "选择工作目录.bat" -Destination dist/Wang/
Copy-Item -LiteralPath README.md -Destination dist/Wang/
Copy-Item -LiteralPath THIRD_PARTY_NOTICES.txt -Destination dist/Wang/
$zip = Join-Path $PSScriptRoot "dist/Wang_V13_alpha_Windows_candidate.zip"
Invoke-Checked "collect table validation" {
    python -m tooling.collect_inventory build/Wang/COLLECT-00.toc dist/Wang dist/collect-inventory.json
}
Invoke-Checked "verify collected Windows runtime policy" {
    python -m tooling.windows_system_crt --verify dist/collect-inventory.json
}
$collect = Get-Content -Raw -LiteralPath "dist/collect-inventory.json" | ConvertFrom-Json -AsHashtable
$internalFiles = @($collect.internal_hashes.Keys)
$compileEnv = @{
    internal_allowlist = $internalFiles
    internal_hashes = $collect.internal_hashes
    collect_hashes = @{}

    diagnostic_only = $true
    source_commit = $sourceCommit
    pull_request_head = $env:WJ_PULL_REQUEST_HEAD
    runner_os = $env:RUNNER_OS
    runner_arch = $env:RUNNER_ARCH
    image_os = $env:ImageOS
    image_version = $env:ImageVersion
    python = (python -VV | Out-String).Trim()
    dependencies = @(python -m pip list --format freeze)
}
if ($LASTEXITCODE -ne 0) { throw "dependency inventory failed" }
foreach ($name in $collect.files.Keys) { $compileEnv.collect_hashes[$name] = $collect.files[$name].output_sha256 }
$manifestPath = Join-Path $PSScriptRoot "dist/build-environment.json"
$compileEnv | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 $manifestPath
Invoke-Checked "candidate ZIP inspection" { python -m tooling.portable_package build dist/Wang $zip --provenance $manifestPath }
# The archive member list is recorded for a human/independent dependency audit.
# A fresh directory scan is not itself evidence that every dependency is safe.
$inventoryPath = Join-Path $PSScriptRoot "dist/internal-dependencies.txt"
$internalFiles | Sort-Object | Set-Content -LiteralPath $inventoryPath -Encoding utf8
if (!(Test-Path -LiteralPath $inventoryPath)) { throw "Missing internal inventory" }

# Run the entry point from the actual extracted candidate, not the staging tree.
# Record the independent desktop result separately from the frozen headless test.
$tempBase = if ($env:RUNNER_TEMP) { $env:RUNNER_TEMP } else { [System.IO.Path]::GetTempPath() }
$testRoot = Join-Path $tempBase ("WJ 解压 测试 " + [Guid]::NewGuid().ToString("N"))
try {
    Expand-Archive -LiteralPath $zip -DestinationPath $testRoot
    $wang = Join-Path $testRoot "Wang"
    Invoke-Checked "extracted bytes" { python -m tooling.portable_package verify-extraction $wang $zip }
    $fixtureZip = Join-Path $testRoot "synthetic.zip"
    Invoke-Checked "isolated frozen self-test and restore" {
        python -m tooling.windows_frozen_probe $wang --report dist/windows-frozen-smoke.json --desktop-fixture $fixtureZip
    }
    # Detect writes into the extracted program directory during headless checks.
    Invoke-Checked "post-restore bytes" { python -m tooling.portable_package verify-extraction $wang $zip }
    Get-Content -LiteralPath ($zip + ".sha256")
    Copy-Item -LiteralPath $fixtureZip -Destination dist/windows-synthetic.zip
    # Bind the desktop result to the exact extracted executable and archive.
    $desktopExe = Join-Path $wang "Wang.exe"
    $desktopReport = Join-Path $PSScriptRoot "dist/windows-desktop-smoke.json"
    $zipBefore = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
    $exeBefore = (Get-FileHash -LiteralPath $desktopExe -Algorithm SHA256).Hash.ToLowerInvariant()
    $frozenReport = Get-Content -Raw -LiteralPath 'dist/windows-frozen-smoke.json' | ConvertFrom-Json
    if ($frozenReport.exe_sha256 -ne $exeBefore -or $frozenReport.result -ne 'frozen_headless_pass') {
        throw "Frozen probe does not match desktop executable"
    }
    & ./tooling/windows_desktop_probe.ps1 -SyntheticBackup $fixtureZip -Exe (Join-Path $wang "Wang.exe") -ResultPath (Join-Path $PSScriptRoot "dist/windows-desktop-smoke.json")
    Assert-TrackedSource
    Invoke-Checked "post-desktop bytes" { python -m tooling.portable_package verify-extraction $wang $zip }
    if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $zipBefore -or
        (Get-FileHash -LiteralPath $desktopExe -Algorithm SHA256).Hash -ne $exeBefore) {
        throw "Candidate changed during native desktop checks"
    }
    $desktopEvidence = Get-Content -Raw -LiteralPath $desktopReport | ConvertFrom-Json -AsHashtable
    $desktopEvidence['source_sha'] = $sourceCommit
    $desktopEvidence['zip_sha256'] = $zipBefore
    $desktopEvidence['exe_sha256'] = $exeBefore
    $desktopEvidence['run_id'] = $env:GITHUB_RUN_ID
    $desktopEvidence['run_attempt'] = $env:GITHUB_RUN_ATTEMPT
    $desktopEvidence | ConvertTo-Json -Depth 6 | Set-Content -Encoding utf8 -LiteralPath $desktopReport
} finally {
    if (Test-Path -LiteralPath $testRoot) { Remove-Item -LiteralPath $testRoot -Recurse -Force }
}
