"""Render the pixel dog logo: uv run --with pillow python scripts/render_logo.py."""

from pathlib import Path

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
FRAMES = 32


def heart(draw, x, y, color):
    for row, line in enumerate(("0110110", "1111111", "1111111", "0111110", "0011100", "0001000")):
        for col, cell in enumerate(line):
            if cell == "1":
                draw.point((x + col, y + row), fill=color)


def frame(index):
    canvas = Image.new("RGB", (80, 64), "black")
    draw = ImageDraw.Draw(canvas)
    phase = index % 8
    bob = 1 if phase in (2, 3, 6, 7) else 0

    def box(coords, color="white"):
        x1, y1, x2, y2 = coords
        draw.rectangle((x1, y1 + bob, x2, y2 + bob), fill=color)

    # Far legs cycle opposite the near legs, with muted shading for depth.
    for anchor, offset in ((26, 0), (45, 4)):
        shift = (-2, -1, 0, 1, 2, 1, 0, -1)[(phase + offset) % 8]
        box((anchor + shift, 43, anchor + shift + 3, 52), "#888888")
        box((anchor + shift, 51, anchor + shift + 5, 53), "#888888")

    # Tail, broad body, neck, head, floppy ear and projecting muzzle.
    wag = 1 if phase < 4 else -1
    box((17, 34, 23, 38))
    box((14, 29 + wag, 18, 35))
    box((12, 25 + wag, 15, 30 + wag))
    box((22, 33, 48, 44))
    box((25, 31, 45, 45))
    box((44, 27, 52, 40))
    box((45, 23, 57, 33))
    box((48, 21, 55, 24))
    box((54, 28, 63, 34))
    box((62, 28, 64, 30), "#aaaaaa")
    box((45, 25, 49, 35), "#aaaaaa")
    box((46, 26, 48, 34), "#666666")
    box((54, 25, 55, 26), "black")
    box((58, 33, 62, 33), "black")

    for anchor, offset in ((25, 4), (46, 0)):
        shift = (-3, -2, 0, 2, 3, 2, 0, -2)[(phase + offset) % 8]
        lift = 1 if (phase + offset) % 8 in (1, 2, 3) else 0
        box((anchor, 42, anchor + 3, 47))
        box((anchor + shift, 47, anchor + shift + 3, 52 - lift))
        box((anchor + shift, 51 - lift, anchor + shift + 5, 53 - lift))

    # Hearts start at the mouth and drift upward in a continuous loop.
    for offset in (0, 11, 22):
        age = (index + offset) % FRAMES
        x = 64 + age // 9
        y = 29 - age
        shade = "white" if age < 22 else "#888888"
        heart(draw, x, y, shade)

    return canvas.resize((480, 384), Image.Resampling.NEAREST)


if __name__ == "__main__":
    frames = [frame(i) for i in range(FRAMES)]
    destination = ROOT / "assets" / "logo.gif"
    frames[0].save(destination, save_all=True, append_images=frames[1:], duration=90, loop=0, disposal=2)
    print(destination)
