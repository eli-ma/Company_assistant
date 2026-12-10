"""Пиксельный знак Помощника."""

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent
PALETTE = {
    ".": (0, 0, 0, 0),
    "B": (0x02, 0x0B, 0x12, 255),
    "Y": (0xFE, 0xD1, 0x41, 255),
    "L": (0xFB, 0xD8, 0x72, 255),
    "W": (0xFF, 0xFF, 0xFF, 255),
    "P": (0xC4, 0xC8, 0xEB, 255),
}

def build() -> Image.Image:
    image = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    pixels = image.load()

    def put(x: int, y: int, color: str, mirror: bool = True) -> None:
        if 0 <= x < 32 and 0 <= y < 32:
            pixels[x, y] = PALETTE[color]
        twin = 31 - x
        if mirror and twin != x and 0 <= twin < 32 and 0 <= y < 32:
            pixels[twin, y] = PALETTE[color]

    def fill_circle(cx: float, cy: float, radius: float, color: str) -> None:
        limit = radius * radius
        for y in range(32):
            for x in range(16):
                dx = x + 0.5 - cx
                dy = y + 0.5 - cy
                if dx * dx + dy * dy <= limit:
                    put(x, y, color)

    fill_circle(16, 14, 11, "B")
    fill_circle(16, 14, 10, "Y")
    for y, x0, x1 in ((1, 14, 17), (2, 14, 17)):
        for x in range(x0, x1 + 1):
            put(x, y, "P", mirror=False)
    for y in (3, 4, 5):
        put(15, y, "B", mirror=False)
        put(16, y, "B", mirror=False)
    for y, x0, x1, color in (
        (11, 8, 12, "W"),
        (12, 8, 12, "W"),
        (13, 8, 12, "W"),
        (14, 9, 11, "W"),
    ):
        for x in range(x0, x1 + 1):
            put(x, y, color)
    for y, x in ((12, 10), (13, 10), (13, 11)):
        put(x, y, "B")
    for x in (8, 9):
        put(x, 16, "P")
        put(x, 17, "P")
    for x in range(12, 16):
        put(x, 18, "B")
    put(11, 17, "B")
    for y in range(22, 28):
        for x in range(9, 16):
            put(x, y, "Y")
    for y in range(23, 26):
        for x in range(12, 16):
            put(x, y, "L")
    for x in range(9, 23):
        put(x, 22, "B", mirror=False)
        put(x, 27, "B", mirror=False)
    for y in range(22, 28):
        put(9, y, "B", mirror=False)
        put(22, y, "B", mirror=False)
    for y, xs in (
        (23, (7, 8)),
        (24, (6, 7)),
        (25, (5, 6)),
    ):
        for x in xs:
            put(x, y, "B")
    for y in (28, 29, 30):
        for x in (11, 12):
            put(x, y, "B")
    return image


def main() -> None:
    sprite = build()
    png_path = ROOT / "assistant.png"
    ico_path = ROOT / "assistant.ico"
    sizes = (16, 24, 32, 48, 64, 128, 256)
    frames = [sprite.resize((size, size), Image.Resampling.NEAREST) for size in sizes]
    frames[-1].save(png_path)
    frames[-1].save(
        ico_path,
        format="ICO",
        sizes=[(size, size) for size in sizes],
        append_images=frames[:-1],
    )
    print(png_path)
    print(ico_path)


if __name__ == "__main__":
    main()
