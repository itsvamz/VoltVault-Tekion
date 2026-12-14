"""Synthetic diagnostic screens and a VIN label for demos and tests.

sample-health / sample-charge: the original pair (28,500 mi), used by the tests.
demo-ev2505-*: the same screens for EV-2505, the top "Test these next" pack in the
semifinal fleet (48,700 mi on the seed, so the reading sits just above it), plus a
QR label carrying that car's synthetic demo VIN for the "Scan from photo" step.
"""

from pathlib import Path

import qrcode
from PIL import Image, ImageDraw, ImageFont

OUT = Path("data/seed")
OUT.mkdir(exist_ok=True)


def arial(size: int):
    try:
        return ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", size)
    except OSError:
        return ImageFont.load_default(size=size)


font = arial(38)


def screen(name: str, label: str, odometer: str, last: str) -> None:
    image = Image.new("RGB", (1200, 620), "white")
    d = ImageDraw.Draw(image)
    lines = [
        "SAMPLE DIAGNOSTIC SCREEN",
        "Synthetic demonstration - not an OEM certificate",
        label,
        "Date: 2026-11-16",
        f"Odometer: {odometer} mi",
        last,
    ]
    for i, line in enumerate(lines):
        d.text((40, 35 + i * 85), line, fill="#123f3b" if i == 0 else "#222630", font=font)
    image.save(OUT / f"{name}.png")


HEALTH_LAST = "State of charge: 80%"
CHARGE_LAST = "Charge level only - not capacity health"

screen("sample-health", "Battery health: 92%", "28500", HEALTH_LAST)
screen("sample-charge", "Battery: 80%", "28500", CHARGE_LAST)
screen("demo-ev2505-health", "Battery health: 84%", "48820", HEALTH_LAST)
screen("demo-ev2505-charge", "Battery: 80%", "48820", CHARGE_LAST)

# EV-2505 is the fifth semifinal example: store.py gives it DEMO0000SF0000005.
VIN = "DEMO0000SF0000005"
code = qrcode.make(VIN, box_size=12, border=4).convert("RGB")
label = Image.new("RGB", (code.width + 80, code.height + 150), "white")
label.paste(code, (40, 30))
d = ImageDraw.Draw(label)
d.text((40, code.height + 45), VIN, fill="#222630", font=font)
d.text((40, code.height + 95), "Synthetic demo VIN", fill="#555b66", font=arial(26))
label.save(OUT / "demo-ev2505-vin.png")
