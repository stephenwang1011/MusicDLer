param([switch]$InstallBuildDependencies, [switch]$CreateZip)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if ($InstallBuildDependencies) {
    python -m pip install -r requirements-build.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
}
python packaging_assets.py
if ($LASTEXITCODE -ne 0) { throw 'Asset preparation failed' }
python -m unittest -q test_backend test_progress test_tagging test_sources test_quality_options test_fallback test_pagination test_download_tasks
if ($LASTEXITCODE -ne 0) { throw 'Backend regression tests failed' }
$bundle = Join-Path $PSScriptRoot 'dist\MusicDLer-Portable-1.5.0'
$runtimeBackup = Join-Path $PSScriptRoot ('build\runtime-backup-' + [guid]::NewGuid().ToString('N'))
$preserved = @('data', 'Downloads') | Where-Object { Test-Path (Join-Path $bundle $_) }
if ($preserved) {
    New-Item -ItemType Directory -Path $runtimeBackup -Force | Out-Null
    foreach ($name in $preserved) {
        Copy-Item -LiteralPath (Join-Path $bundle $name) -Destination $runtimeBackup -Recurse
    }
}
try {
    python -m PyInstaller --noconfirm MusicDL.spec
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }
} finally {
    foreach ($name in $preserved) {
        New-Item -ItemType Directory -Path $bundle -Force | Out-Null
        Copy-Item -LiteralPath (Join-Path $runtimeBackup $name) -Destination $bundle -Recurse -Force
    }
}
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'README.txt') -Destination $bundle
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'THIRD-PARTY-NOTICES.txt') -Destination $bundle
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'licenses') -Destination $bundle -Recurse -Force
$report = Join-Path $PSScriptRoot 'build\frozen-self-test.json'
$test = Start-Process -FilePath (Join-Path $bundle 'MusicDLer.exe') -ArgumentList @('--self-test', '--report', $report) -PassThru -WindowStyle Hidden
if (-not $test.WaitForExit(90000)) { $test.Kill(); throw 'Self-test timed out' }
if ($test.ExitCode -ne 0 -or -not (Test-Path $report)) { throw 'Frozen self-test failed' }
$result = Get-Content -LiteralPath $report -Raw | ConvertFrom-Json
if (-not $result.ok) { throw 'Frozen self-test reported failure' }
Get-Content -LiteralPath $report
Write-Output "Bundle ready: $bundle"
if ($CreateZip) {
    python make_portable.py
    if ($LASTEXITCODE -ne 0) { throw 'ZIP packaging failed' }
}
