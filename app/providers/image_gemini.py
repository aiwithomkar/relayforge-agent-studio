from __future__ import annotations

import os

from google import genai
from google.genai import types

from app.core.config import settings
from app.providers.image_base import ImageProvider, ImageResult


class GeminiImageProvider(ImageProvider):
    """Direct server-only Google Gen AI adapter; no proxy or shared key alias."""

    async def generate(self,prompt:str,references:list[bytes])->ImageResult:
        client=genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        contents:list[object]=[prompt]
        contents.extend(types.Part.from_bytes(data=data,mime_type="image/png") for data in references)
        response=await client.aio.models.generate_content(
            model=settings.gemini_image_model,
            contents=contents,
            config=types.GenerateContentConfig(response_modalities=["IMAGE"],image_config=types.ImageConfig(aspect_ratio="16:9",image_size="2K")),
        )
        for candidate in response.candidates or []:
            for part in candidate.content.parts or []:
                if part.inline_data and part.inline_data.data:
                    return ImageResult(part.inline_data.data,"google_gemini",settings.gemini_image_model,getattr(response,"response_id",None))
        raise RuntimeError("Gemini returned no image bytes")
