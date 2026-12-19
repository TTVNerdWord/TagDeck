"""Regenerate the app icon assets (development helper; Pillow is not a runtime dependency)."""

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"


def build_icon(size: int = 512) -> Image.Image:
    scale = size / 512
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def box(x1: float, y1: float, x2: float, y2: float) -> tuple[int, int, int, int]:
        return tuple(round(value * scale) for value in (x1, y1, x2, y2))

    def line(x1: float, y1: float, x2: float, y2: float) -> list[tuple[int, int]]:
        return [(round(x1 * scale), round(y1 * scale)), (round(x2 * scale), round(y2 * scale))]

    draw.rounded_rectangle(box(12, 12, 500, 500), radius=round(112 * scale), fill="#18211c")
    # Soft highlight in the upper-left corner.
    draw.ellipse(box(-110, -160, 360, 250), fill="#223327")
    draw.rounded_rectangle(box(12, 12, 500, 500), radius=round(112 * scale), outline="#2e4435", width=max(2, round(6 * scale)))

    # Back card.
    draw.rounded_rectangle(box(150, 300, 450, 424), radius=round(38 * scale), fill="#f3efe2")
    draw.ellipse(box(386, 346, 422, 382), fill="#18211c")
    draw.line(line(205, 350, 310, 350), fill="#9ba88c", width=max(2, round(11 * scale)))
    draw.line(line(205, 378, 280, 378), fill="#9ba88c", width=max(2, round(11 * scale)))

    # Main lime tag.
    draw.polygon(
        [(92 * scale, 92 * scale), (285 * scale, 92 * scale), (414 * scale, 206 * scale), (285 * scale, 320 * scale), (92 * scale, 320 * scale)],
        fill="#c7ef5b",
    )
    draw.rounded_rectangle(box(92, 92, 182, 320), radius=round(42 * scale), fill="#c7ef5b")
    draw.ellipse(box(128, 192, 174, 238), fill="#18211c")
    draw.line(line(220, 170, 318, 170), fill="#365121", width=max(2, round(15 * scale)))
    draw.line(line(220, 202, 286, 202), fill="#365121", width=max(2, round(15 * scale)))
    draw.line(line(220, 236, 300, 236), fill="#365121", width=max(2, round(15 * scale)))

    return image


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    master = build_icon(512)
    master.save(ASSETS / "tagdeck.png")
    master.save(
        ASSETS / "tagdeck.ico",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("Wrote assets/tagdeck.png and assets/tagdeck.ico")


if __name__ == "__main__":
    main()
