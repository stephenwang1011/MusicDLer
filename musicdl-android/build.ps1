param([switch]$SkipChecks, [switch]$LiveChecks, [switch]$UseTestCertificate)
$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$signingFile = Join-Path $project 'signing.properties'
$keyFile = Join-Path $project 'release-signing.jks'
Push-Location $project
try {
    if ($env:MUSICDL_CI_RELEASE_SIGNING -eq 'true') {
        if (-not (Test-Path -LiteralPath $keyFile)) { throw 'CI release keystore missing' }
    } elseif (-not $UseTestCertificate -and -not (Test-Path -LiteralPath $signingFile)) {
        if (Test-Path -LiteralPath $keyFile) { throw 'Signing properties missing. Restore them before building; do not replace the existing key.' }
        $random = New-Object byte[] 32
        [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($random)
        $env:MUSICDL_SIGNING_PASSWORD = [BitConverter]::ToString($random).Replace('-', '').ToLowerInvariant()
        & (Join-Path $env:JAVA_HOME 'bin/keytool.exe') -genkeypair -keystore $keyFile -storepass:env MUSICDL_SIGNING_PASSWORD -keypass:env MUSICDL_SIGNING_PASSWORD -alias musicdl -keyalg RSA -keysize 3072 -validity 10000 -dname 'CN=MusicDL Local Android Build' -noprompt
        if ($LASTEXITCODE -ne 0) { throw 'Signing key creation failed' }
        @("storeFile=release-signing.jks", "storePassword=$env:MUSICDL_SIGNING_PASSWORD", 'keyAlias=musicdl', "keyPassword=$env:MUSICDL_SIGNING_PASSWORD") | Set-Content -LiteralPath $signingFile -Encoding ascii
        Remove-Item Env:MUSICDL_SIGNING_PASSWORD
    }
    if (-not $SkipChecks) {
        $checks = @(':app:testDebugUnitTest', ':app:lintRelease')
        if ($LiveChecks) { $checks += '-PliveMusic' }
        & .\gradlew.bat @checks --console=plain
        if ($LASTEXITCODE -ne 0) { throw 'Android validation failed' }
    }
    $buildArguments = @(':app:assembleRelease', '--console=plain')
    if ($UseTestCertificate) { $buildArguments += '-PuseTestCertificate' }
    & .\gradlew.bat @buildArguments
    if ($LASTEXITCODE -ne 0) { throw 'Android release build failed' }
    $metadata = Get-Content -LiteralPath 'app/build/outputs/apk/release/output-metadata.json' -Raw | ConvertFrom-Json
    $version = $metadata.elements[0].versionName
    $apk = Join-Path $project "app/build/outputs/apk/release/$($metadata.elements[0].outputFile)"
    $destination = Join-Path $project 'dist'
    New-Item -ItemType Directory -Path $destination -Force | Out-Null
    $suffix = if ($UseTestCertificate) { '-device-release' } else { '' }
    $published = Join-Path $destination "MusicDLer-Android-$version$suffix.apk"
    Copy-Item -LiteralPath $apk -Destination $published -Force
    $sdk = $env:ANDROID_HOME
    $signTool = Get-ChildItem -LiteralPath (Join-Path $sdk 'build-tools') -Directory | Sort-Object Name -Descending | ForEach-Object { Join-Path $_.FullName 'apksigner.bat' } | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    & $signTool verify --verbose $published
    if ($LASTEXITCODE -ne 0) { throw 'APK signature verification failed' }
    $hash = (Get-FileHash -LiteralPath $published -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $([IO.Path]::GetFileName($published))" | Set-Content -LiteralPath "$published.sha256" -Encoding ascii
    Write-Output "APK ready: $published"
    Get-Item -LiteralPath $published | Select-Object FullName,Length
} finally {
    Remove-Item Env:MUSICDL_SIGNING_PASSWORD -ErrorAction SilentlyContinue
    Pop-Location
}
