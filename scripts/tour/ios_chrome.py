#!/usr/bin/env python3
# Copyright (c) 2026 ROKCT INTELLIGENCE (PTY) LTD
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
"""Finish the tour's iOS-pass captures as App Store screenshots.

The iOS legs run the tour with iOS platform behaviour and an iPhone/iPad
safe area (see templates/tour-app/guided_tour_test.dart _applyTourPlatform),
so the top and bottom insets of every capture are app background. This
draws iOS chrome into them: a status bar (9:41, signal, Wi-Fi, battery) and
the home indicator. The captures are already at the native App Store sizes.

Usage:
  ios_chrome.py --shots tour_screenshots_iphone --out marketing/tour/appstore/iphone-6.9 --device phone
  ios_chrome.py --shots tour_screenshots_ipad   --out marketing/tour/appstore/ipad-13   --device tablet
"""
import argparse
import os
import sys

from PIL import Image, ImageDraw, ImageFont

# Safe-area heights in points, matching _applyTourPlatform.
INSETS = {"phone": (62, 34), "tablet": (24, 20)}
SIZES = {"phone": (1320, 2868), "tablet": (2752, 2064)}
FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)


def font(size):
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def ink_for(rgb):
    r, g, b = rgb[:3]
    return (0, 0, 0) if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else (255, 255, 255)


def chrome(img, device):
    w, h = img.size
    scale = w / (440 if device == "phone" else 1376)  # pixels per point
    top_pt, bottom_pt = INSETS[device]
    top, bottom = round(top_pt * scale), round(bottom_pt * scale)
    d = ImageDraw.Draw(img)
    bg = img.getpixel((w // 2, max(1, top // 4)))
    ink = ink_for(bg)
    # Status bar: time on the left, signal / Wi-Fi / battery on the right.
    fs = round((17 if device == "phone" else 13) * scale)
    cy = top // 2 + (round(4 * scale) if device == "phone" else 0)
    f = font(fs)
    d.text((round((58 if device == "phone" else 20) * scale), cy), "9:41", font=f, fill=ink, anchor="lm")
    right = w - round((30 if device == "phone" else 20) * scale)
    # Battery
    bw, bh = round(25 * scale), round(12 * scale)
    bx = right - bw
    d.rounded_rectangle((bx, cy - bh // 2, bx + bw, cy + bh // 2), radius=round(3.5 * scale), outline=ink, width=max(1, round(1.2 * scale)))
    pad = round(2 * scale)
    d.rounded_rectangle((bx + pad, cy - bh // 2 + pad, bx + bw - pad, cy + bh // 2 - pad), radius=round(2 * scale), fill=ink)
    d.rectangle((bx + bw + round(1 * scale), cy - round(2 * scale), bx + bw + round(2.5 * scale), cy + round(2 * scale)), fill=ink)
    # Wi-Fi: three arcs
    wx = bx - round(14 * scale)
    for i, r in enumerate((9, 6, 3)):
        rr = round(r * scale)
        d.arc((wx - rr, cy + round(5 * scale) - rr, wx + rr, cy + round(5 * scale) + rr), 225, 315, fill=ink, width=max(1, round(1.8 * scale)))
    # Signal: four bars
    sx = wx - round(30 * scale)
    for i in range(4):
        bh_i = round((4 + i * 2.5) * scale)
        x0 = sx + i * round(4.5 * scale)
        d.rounded_rectangle((x0, cy + round(5 * scale) - bh_i, x0 + round(3 * scale), cy + round(5 * scale)), radius=max(1, round(0.8 * scale)), fill=ink)
    # Home indicator
    hb_bg = img.getpixel((w // 2, h - max(1, bottom // 4)))
    hw, hh = round(139 * scale) if device == "phone" else round(315 * scale), round(5 * scale)
    hy = h - round(8 * scale) - hh
    d.rounded_rectangle(((w - hw) // 2, hy, (w + hw) // 2, hy + hh), radius=hh // 2, fill=ink_for(hb_bg))
    return img


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--shots", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", choices=sorted(SIZES), required=True)
    a = ap.parse_args()
    if not os.path.isdir(a.shots):
        print(f"[ios-chrome] no {a.shots}; nothing to do")
        return 1
    os.makedirs(a.out, exist_ok=True)
    n = 0
    for name in sorted(os.listdir(a.shots)):
        if not name.endswith(".png"):
            continue
        img = Image.open(os.path.join(a.shots, name)).convert("RGB")
        if img.size != SIZES[a.device]:
            print(f"[ios-chrome] {name} is {img.size}, expected {SIZES[a.device]}; resizing", file=sys.stderr)
            img = img.resize(SIZES[a.device], Image.LANCZOS)
        chrome(img, a.device).save(os.path.join(a.out, name), optimize=True)
        n += 1
    print(f"[ios-chrome] {n} screenshots -> {a.out}")
    return 0 if n else 1


if __name__ == "__main__":
    sys.exit(main())
