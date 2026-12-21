"""Generate assets/dekstor.ico without external tooling."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets"
OUT.mkdir(parents=True, exist_ok=True)
size = 256
image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
draw = ImageDraw.Draw(image)
draw.ellipse((6, 6, 250, 250), fill=(49, 214, 255, 30))
draw.ellipse((18, 18, 238, 238), fill=(49, 214, 255, 55))
draw.rounded_rectangle((42, 42, 214, 214), radius=44, fill=(20, 190, 235, 255))
draw.rounded_rectangle((50, 50, 206, 206), radius=38, fill=(9, 30, 45, 255))
for radius, width in ((72, 3), (56, 4), (38, 5)):
    draw.ellipse((128 - radius, 128 - radius, 128 + radius, 128 + radius), outline=(49, 214, 255, 180), width=width)
draw.ellipse((104, 104, 152, 152), fill=(49, 214, 255, 255))
draw.ellipse((113, 113, 143, 143), fill=(235, 252, 255, 255))
draw.arc((50, 50, 206, 206), 200, 350, fill=(167, 139, 250, 255), width=4)
image.save(OUT / "dekstor.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
image.save(OUT / "dekstor.png")
print(f"Wrote {OUT / 'dekstor.ico'}")
