"""Prepare the icon and retain the licenses for bundled dependencies."""

import importlib.metadata as metadata
from pathlib import Path
import shutil
import sys

from packaging.requirements import Requirement
from icon_assets import save_icons
from ui_assets import save_ui_icons

ROOT = Path(__file__).resolve().parent
assets = ROOT / "assets"
assets.mkdir(exist_ok=True)
save_icons(assets)
save_ui_icons(ROOT)

licenses = ROOT / "licenses"
licenses.mkdir(exist_ok=True)
pending, seen = ["musicdl", "Pillow", "pyinstaller"], set()
notices = ["MusicDLer Windows GUI 1.5.0", "Based on musicdl 2.14.2 by CharlesPikachu / Zhenchao Jin.", "Source: https://github.com/CharlesPikachu/musicdl", "musicdl license: PolyForm Noncommercial 1.0.0", "Upstream README also restricts redistribution of packaged distributions without permission.", "This locally built portable copy is for the requesting user's personal, noncommercial use.", "Do not publicly redistribute this package without checking the upstream author's permission.", "UI icons: Lucide 0.468.0 (ISC); license in licenses/Lucide/LICENSE", "Node.js and PyAV runtimes are omitted; the five supported music sources do not require them.", "", "Build environment dependency versions and declared licenses (includes build-only and omitted optional runtimes):"]
while pending:
    name = pending.pop()
    if name.lower() in seen:
        continue
    seen.add(name.lower())
    distribution = metadata.distribution(name)
    title = distribution.metadata["Name"]
    notices.append(f"{title} {distribution.version}: {distribution.metadata.get('License-Expression') or distribution.metadata.get('License') or 'See bundled license / project metadata'}")
    target = licenses / title
    target.mkdir(exist_ok=True)
    for file in distribution.files or []:
        if any(part.lower().startswith(("license", "copying", "notice")) for part in file.parts):
            source = Path(distribution.locate_file(file))
            if source.is_file():
                destination = target / str(file).replace("/", "__").replace("\\", "__")
                shutil.copy2(source, destination)
    for raw in distribution.requires or []:
        requirement = Requirement(raw)
        if not requirement.marker or requirement.marker.evaluate():
            pending.append(requirement.name)
for name in ["LICENSE.txt", "LICENSE"]:
    if (Path(sys.base_prefix) / name).is_file():
        shutil.copy2(Path(sys.base_prefix) / name, licenses / "Python-LICENSE.txt")
(ROOT / "THIRD-PARTY-NOTICES.txt").write_text("\n".join(notices) + "\n", encoding="utf-8")
print(f"Prepared icon and licenses for {len(seen)} dependencies")
