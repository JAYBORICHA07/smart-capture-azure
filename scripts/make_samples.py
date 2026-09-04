"""Generate synthetic receipt images in samples/ for demos and smoke tests.

python scripts/make_samples.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "samples"

RECEIPTS = {
    "receipt-cafe.png": {
        "header": ["BLUE BEAN COFFEE #0142", "221 Market Street", "San Francisco, CA 94105", "Tel (415) 555-0199"],
        "date": "11/18/2026  08:42 AM",
        "items": [("Oat Latte 16oz", 5.75), ("Blueberry Muffin", 3.95), ("Cold Brew 12oz", 4.50)],
        "tax_rate": 0.08625,
        "tip": 2.00,
    },
    "receipt-grocery.png": {
        "header": ["GREENLEAF MARKET", "88 Elm Avenue", "Seattle, WA 98101"],
        "date": "11/22/2026  06:15 PM",
        "items": [
            ("Organic Bananas 2.1lb", 1.87),
            ("Whole Milk 1gal", 4.29),
            ("Sourdough Loaf", 5.49),
            ("Eggs Large 12ct", 3.99),
            ("Chicken Breast 1.5lb", 8.97),
            ("Spinach 10oz", 3.49),
        ],
        "tax_rate": 0.0,
        "tip": None,
    },
    "receipt-hardware.png": {
        "header": ["CORNER HARDWARE CO.", "5 Industrial Way", "Austin, TX 78701"],
        "date": "12/02/2026  11:03 AM",
        "items": [("LED Bulb 4-pack", 12.99), ("Extension Cord 25ft", 18.49), ("Duct Tape", 6.79)],
        "tax_rate": 0.0825,
        "tip": None,
    },
}


def font(size: int) -> ImageFont.ImageFont:
    for name in ("DejaVuSansMono.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", "Courier New.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render(spec: dict) -> Image.Image:
    f, fb = font(22), font(26)
    width, line = 560, 34
    lines: list[tuple[str, ImageFont.ImageFont, str]] = [
        (h, fb if i == 0 else f, "center") for i, h in enumerate(spec["header"])
    ]
    lines += [("", f, "left"), (spec["date"], f, "left"), ("-" * 38, f, "left")]
    subtotal = sum(p for _, p in spec["items"])
    for name, price in spec["items"]:
        lines.append((f"{name:<28}{price:>9.2f}", f, "left"))
    tax = round(subtotal * spec["tax_rate"], 2)
    total = subtotal + tax + (spec["tip"] or 0)
    lines += [
        ("-" * 38, f, "left"),
        (f"{'SUBTOTAL':<28}{subtotal:>9.2f}", f, "left"),
        (f"{'TAX':<28}{tax:>9.2f}", f, "left"),
    ]
    if spec["tip"]:
        lines.append((f"{'TIP':<28}{spec['tip']:>9.2f}", f, "left"))
    lines += [
        (f"{'TOTAL':<28}{total:>9.2f}", f, "left"),
        ("", f, "left"),
        ("VISA ****4417  APPROVED", f, "left"),
        ("", f, "left"),
        ("THANK YOU!", fb, "center"),
    ]

    img = Image.new("RGB", (width, 60 + line * len(lines)), "white")
    draw = ImageDraw.Draw(img)
    y = 30
    for text, fnt, align in lines:
        w = draw.textlength(text, font=fnt)
        x = (width - w) / 2 if align == "center" else 30
        draw.text((x, y), text, fill="black", font=fnt)
        y += line
    return img


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for name, spec in RECEIPTS.items():
        render(spec).save(OUT / name)
        print("wrote", OUT / name)


if __name__ == "__main__":
    main()
