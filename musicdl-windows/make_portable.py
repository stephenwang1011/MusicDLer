import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent
folder = ROOT / "dist" / "MusicDLer-Portable-1.5.0"
archive = folder.parent / "MusicDLer-Windows-x64-Portable-1.5.0.zip"
files = []
unpacked_bytes = 0
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as package:
    for file in sorted(folder.rglob("*")):
        relative = file.relative_to(folder)
        if not file.is_file() or relative.parts[0] in {"data", "Downloads"}:
            continue
        package.write(file, str(Path(folder.name) / relative))
        files.append(str(relative))
        unpacked_bytes += file.stat().st_size
manifest = {
    "app_version": "1.5.0", "musicdl_version": "2.14.2", "platform": "Windows x64",
    "archive": archive.name, "bytes": archive.stat().st_size, "file_count": len(files),
    "unpacked_bytes": unpacked_bytes,
    "sha256": hashlib.file_digest(archive.open("rb"), "sha256").hexdigest(),
    "exe_sha256": hashlib.file_digest((folder / "MusicDLer.exe").open("rb"), "sha256").hexdigest(),
}
(folder.parent / "build-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
print(json.dumps(manifest, indent=2))
