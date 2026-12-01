"""Render pinned Lucide icons into DPI-independent build assets."""

from pathlib import Path
import xml.etree.ElementTree as ET

LUCIDE_VERSION = "0.468.0"
ICONS = {
    "search": ("muted", "white"), "download": ("white",), "folder": ("muted",),
    "folder-open": ("muted",), "square": ("muted", "white"), "check-check": ("muted",),
    "list-x": ("muted",), "chevron-down": ("muted",), "chevron-up": ("muted",),
    "trash-2": ("muted",), "disc-3": ("muted",), "circle-check": ("success",),
    "circle-alert": ("error",), "square-check": ("accent",),
}
COLORS = {"muted": "#72808d", "white": "#ffffff", "success": "#21866b", "error": "#c84b60", "accent": "#2469df"}


def save_ui_icons(root):
    import requests
    import resvg_py
    from PIL import Image

    root = Path(root)
    vendor = root / "assets" / "vendor" / "lucide"
    output = root / "assets" / "ui"
    vendor.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    for name, colors in ICONS.items():
        source = vendor / f"{name}.svg"
        if not source.is_file():
            response = requests.get(f"https://raw.githubusercontent.com/lucide-icons/lucide/{LUCIDE_VERSION}/icons/{name}.svg", timeout=20)
            response.raise_for_status()
            source.write_bytes(response.content)
        for color in colors:
            svg = ET.fromstring(source.read_bytes())
            size = 256 if name == "disc-3" else 80
            svg.set("width", str(size))
            svg.set("height", str(size))
            svg.set("stroke", COLORS[color])
            svg.set("stroke-width", "1.6" if name == "disc-3" else "1.8")
            (output / f"{name}-{color}.png").write_bytes(resvg_py.svg_to_bytes(svg_string=ET.tostring(svg, encoding="unicode")))
    with Image.open(output / "chevron-down-muted.png") as chevron:
        for name, angle in (("chevron-left", -90), ("chevron-right", 90)):
            chevron.rotate(angle).save(output / f"{name}-muted.png")
    license_path = root / "licenses" / "Lucide" / "LICENSE"
    license_path.parent.mkdir(parents=True, exist_ok=True)
    if not license_path.is_file():
        response = requests.get(f"https://raw.githubusercontent.com/lucide-icons/lucide/{LUCIDE_VERSION}/LICENSE", timeout=20)
        response.raise_for_status()
        license_path.write_bytes(response.content)


if __name__ == "__main__":
    save_ui_icons(Path(__file__).resolve().parent)
