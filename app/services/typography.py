from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    return ImageFont.load_default()


def composite_headline(base: bytes, headline: str = "10 MIN\nPROFIT?") -> bytes:
    image=Image.open(BytesIO(base)).convert("RGB").resize((1280,720))
    draw=ImageDraw.Draw(image)
    draw.rounded_rectangle((635,85,1230,410),radius=28,fill=(9,11,16,228),outline="#ff4d5f",width=8)
    draw.multiline_text((932,245),headline,font=_font(102),anchor="mm",align="center",spacing=2,fill="#f5f4ee",stroke_width=5,stroke_fill="#090b10")
    out=BytesIO(); image.save(out,"PNG"); return out.getvalue()

