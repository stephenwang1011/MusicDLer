param([Parameter(Mandatory=$true)][string]$Ffmpeg)
$ErrorActionPreference = 'Stop'
$destination = Join-Path $PSScriptRoot '../app/src/androidTest/assets'
New-Item -ItemType Directory -Path $destination -Force | Out-Null
$formats = @(
    @{ Ext = 'mp3'; Codec = 'libmp3lame'; Rate = '128k' },
    @{ Ext = 'flac'; Codec = 'flac'; Rate = '1000k' },
    @{ Ext = 'm4a'; Codec = 'aac'; Rate = '128k' },
    @{ Ext = 'ogg'; Codec = 'libvorbis'; Rate = '192k' }
)
foreach ($format in $formats) {
    & $Ffmpeg -hide_banner -loglevel error -nostdin -y -f lavfi -i 'sine=frequency=440:duration=3' -ar 44100 -ac 2 -c:a $format.Codec -b:a $format.Rate (Join-Path $destination "tone.$($format.Ext)")
    if ($LASTEXITCODE -ne 0) { throw "Failed to generate $($format.Ext)" }
}
& $Ffmpeg -hide_banner -loglevel error -nostdin -y -f lavfi -i 'anullsrc=r=96000:cl=mono' -t 3 -c:a flac -sample_fmt s32 -bits_per_raw_sample 24 (Join-Path $destination 'tone-hires.flac')
if ($LASTEXITCODE -ne 0) { throw 'Failed to generate Hi-Res FLAC' }
