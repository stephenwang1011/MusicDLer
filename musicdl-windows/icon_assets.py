"""Render launcher icons with strokes aligned to each target pixel grid."""

from PIL import Image, ImageDraw

ICON_SIZES = (16, 20, 24, 28, 32, 40, 48, 56, 64, 72, 80, 96, 128, 192, 256)


def render_icon(size):
    scale = 8 if size <= 64 else 4
    image = Image.new("RGBA", (size * scale, size * scale))
    draw = ImageDraw.Draw(image)

    def box(coordinates):
        return tuple(round(value * scale) for value in coordinates)

    padding = max(1, round(size * 0.035))
    draw.rounded_rectangle(box((padding, padding, size - padding, size - padding)), radius=round(size * 0.16 * scale), fill="#cc2640")
    stroke = max(2, round(size * 0.065))
    left, right = round(size * 0.38), round(size * 0.65)
    top, rise = round(size * 0.22), round(size * 0.075)
    head_width, head_height = max(4, round(size * 0.21)), max(3, round(size * 0.17))
    for x, y, bottom in ((left, top, round(size * 0.66)), (right, top + rise, round(size * 0.74))):
        draw.rectangle(box((x, y, x + stroke, bottom)), fill="white")
        draw.ellipse(box((x + stroke - head_width, bottom - head_height / 2, x + stroke, bottom + head_height / 2)), fill="white")
    draw.polygon([box(point) for point in ((left, top), (right + stroke, top + rise), (right + stroke, top + rise + stroke), (left, top + stroke))], fill="white")
    return image.resize((size, size), Image.Resampling.LANCZOS)


def save_icons(folder):
    frames = [render_icon(size) for size in ICON_SIZES]
    frames[-1].save(folder / "musicdl.ico", sizes=[frame.size for frame in frames], append_images=frames[:-1])
    render_icon(1024).save(folder / "musicdl.png")
