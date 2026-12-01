param([switch]$SkipWindows, [switch]$SkipAndroid)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$out = Join-Path $root 'musicdl-releases'
New-Item -ItemType Directory -Path $out -Force | Out-Null
if (-not $SkipWindows) {
    Push-Location $root
    try { & (Join-Path $root 'musicdl-windows/build.ps1') -CreateZip }
    finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw 'Windows build failed' }
    $zip = Get-ChildItem -LiteralPath (Join-Path $root 'musicdl-windows/dist') -Filter 'MusicDLer-Windows-x64-Portable-*.zip' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $zip) { throw 'Windows ZIP not found' }
    Copy-Item -LiteralPath $zip.FullName -Destination $out -Force
}
if (-not $SkipAndroid) {
    & (Join-Path $root 'musicdl-android/build.ps1')
    if ($LASTEXITCODE -ne 0) { throw 'Android build failed' }
    $apk = Get-ChildItem -LiteralPath (Join-Path $root 'musicdl-android/dist') -Filter 'MusicDLer-Android-*.apk' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $apk) { throw 'Android APK not found' }
    Copy-Item -LiteralPath $apk.FullName -Destination $out -Force
}
Write-Output "Packages ready: $out"
