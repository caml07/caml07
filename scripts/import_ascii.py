#!/usr/bin/env python3
"""Convert the local Fastfetch image pool to fixed-size ASCII portraits."""
import argparse
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT = 44, 22
RAMP = " .:-=+*#%@"


def portrait(path):
    with Image.open(path) as image:
        rgb = ImageOps.fit(image.convert("RGB"), (WIDTH, WIDTH), method=Image.Resampling.LANCZOS)
        rgb = rgb.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
        gray = ImageOps.autocontrast(rgb.convert("L"), cutoff=1)
        art = "\n".join(
            "".join(RAMP[round(gray.getpixel((x, y)) * (len(RAMP) - 1) / 255)]
                    for x in range(WIDTH)).rstrip()
            for y in range(HEIGHT)
        ) + "\n"
        colors = "\n".join(
            "".join("%02x%02x%02x" % rgb.getpixel((x, y)) for x in range(WIDTH))
            for y in range(HEIGHT)
        ) + "\n"
        return art, colors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    images = sorted(args.source.glob("*.webp"))
    if not images:
        parser.error("source must contain normalized WebP images")
    output = ROOT / "portraits"
    output.mkdir(exist_ok=True)
    seen = set()
    # Interleave color families instead of showing six similar portraits in a row.
    images.sort(key=lambda path: (path.name.split("-")[1], path.name))
    for path in images:
        art, colors = portrait(path)
        if art not in seen:
            (output / f"{path.stem}.txt").write_text(art, encoding="ascii")
            (output / f"{path.stem}.rgb").write_text(colors, encoding="ascii")
            seen.add(art)
    print(f"Converted {len(images)} source images into {len(seen)} ASCII portraits.")


if __name__ == "__main__":
    main()
