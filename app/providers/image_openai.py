from __future__ import annotations

import base64
from io import BytesIO

from openai import AsyncOpenAI

from app.core.config import settings
from app.providers.image_base import ImageProvider, ImageResult


class OpenAIImageProvider(ImageProvider):
    """Direct server-only OpenAI adapter. Calls occur only from an authorized managed run."""

    def __init__(self, client: AsyncOpenAI):
        self.client = client

    async def generate(self, prompt: str, references: list[bytes]) -> ImageResult:
        if references:
            files=[]
            for index,data in enumerate(references):
                item=BytesIO(data); item.name=f"reference-{index:02d}.png"; files.append(item)
            response = await self.client.images.edit(model=settings.image_model,image=files,prompt=prompt,size="1536x1024",quality="high")
        else:
            response = await self.client.images.generate(model=settings.image_model,prompt=prompt,size="1536x1024",quality="high")
        item = response.data[0]
        if not item.b64_json:
            raise RuntimeError("provider returned no image bytes")
        return ImageResult(base64.b64decode(item.b64_json), "openai", settings.image_model, None)

