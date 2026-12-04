#!/usr/bin/env python3
"""Re-target the tour's store stills to the App Store's required sizes.

The tour captures on Android emulators and assemble.py renders framed,
captioned store stills (<out>/store/NN-key.png on the phone canvas,
<out>/tablet/store/NN-key.png on the tablet canvas). Flutter draws the same
pixels on iOS, and the stills are a framed mockup on a flat brand background,
so no Mac or iOS simulator is needed: each still is scaled to fit the Apple
canvas and the background is extended to fill it.

Outputs (App Store Connect's largest slots, which Apple scales down for
smaller devices):
  <out>/appstore/iphone-6.9/NN-key.png   1320x2868 portrait
  <out>/appstore/ipad-13/NN-key.png      2752x2064 landscape (tablet stills are landscape)

Usage: app_store_sizes.py --out marketing/tour
"""
import argparse
import os
import sys

from PIL import Image

TARGETS = [
    # (source store dir relative to --out, dest dir, size)
    ("store", "appstore/iphone-6.9", (1320, 2868)),
    ("tablet/store", "appstore/ipad-13", (2752, 2064)),
]


def edge_colour(img):
    """Most common colour along the border: the still's flat background."""
    w, h = img.size
    px = img.load()
    counts = {}
    for x in range(0, w, max(1, w // 64)):
        for y in (0, h - 1):
            counts[px[x, y]] = counts.get(px[x, y], 0) + 1
    for y in range(0, h, max(1, h // 64)):
        for x in (0, w - 1):
            counts[px[x, y]] = counts.get(px[x, y], 0) + 1
    return max(counts, key=counts.get)


def retarget(src, size):
    img = Image.open(src).convert("RGB")
    tw, th = size
    scale = min(tw / img.width, th / img.height)
    resized = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    canvas = Image.new("RGB", size, edge_colour(img))
    canvas.paste(resized, ((tw - resized.width) // 2, (th - resized.height) // 2))
    return canvas


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, help="tour output dir (holds store/ and tablet/store/)")
    args = ap.parse_args()
    made = 0
    for src_rel, dst_rel, size in TARGETS:
        src_dir = os.path.join(args.out, src_rel)
        if not os.path.isdir(src_dir):
            print(f"[appstore] no {src_dir}, skipping {dst_rel}")
            continue
        dst_dir = os.path.join(args.out, dst_rel)
        os.makedirs(dst_dir, exist_ok=True)
        for name in sorted(os.listdir(src_dir)):
            # Only the numbered stills; skip feature-graphic/icon assets.
            if not (name.endswith(".png") and name[:2].isdigit()):
                continue
            retarget(os.path.join(src_dir, name), size).save(os.path.join(dst_dir, name), optimize=True)
            made += 1
        print(f"[appstore] {dst_rel}: {size[0]}x{size[1]}")
    if made == 0:
        print("[appstore] no store stills found", file=sys.stderr)
        return 1
    print(f"[appstore] wrote {made} App Store screenshots")
    return 0


if __name__ == "__main__":
    sys.exit(main())
