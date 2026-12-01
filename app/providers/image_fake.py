from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageDraw

from app.providers.image_base import ImageProvider, ImageResult


class FakeImageProvider(ImageProvider):
    async def generate(self, prompt: str, references: list[bytes]) -> ImageResult:
        image = Image.new("RGB", (1280, 720), "#090b10")
        draw = ImageDraw.Draw(image)
        draw.polygon([(0, 0), (790, 0), (610, 720), (0, 720)], fill="#16243a")
        draw.ellipse((94, 120, 474, 500), fill="#c98d6b", outline="#f5f4ee", width=8)
        draw.polygon([(70, 690), (164, 390), (410, 390), (560, 690)], fill="#234e70")
        draw.rounded_rectangle((780, 460, 1160, 620), radius=42, fill="#ff4d5f")
        draw.line((860, 180, 1110, 320), fill="#f4bb55", width=18)
        draw.ellipse((1050, 260, 1138, 348), outline="#f4bb55", width=14)
        out = BytesIO()
        image.save(out, format="PNG")
        return ImageResult(out.getvalue(), "fixture", "deterministic-pillow-v1", None)

