from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def _flag(name: str, default: bool = False) -> bool:
    return os.getenv(name, "1" if default else "0").strip().lower() in {"1", "true", "yes", "on"}


def _bounded_int(name: str, default: int, ceiling: int, minimum: int = 0) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        value = default
    return max(minimum, min(value, ceiling))


@dataclass(frozen=True)
class Settings:
    database_path: Path = Path(os.getenv("DATABASE_PATH", str(ROOT / "workspace/relayforge.sqlite3")))
    run_root: Path = Path(os.getenv("RUN_ROOT", str(ROOT / "workspace/runs")))
    port: int = _bounded_int("PORT", 3000, 65535, 1)
    openai_key_configured: bool = bool(os.getenv("OPENAI_API_KEY"))
    gemini_key_configured: bool = bool(os.getenv("GEMINI_API_KEY"))
    youtube_key_configured: bool = bool(os.getenv("YOUTUBE_API_KEY"))
    manager_model: str = os.getenv("OPENAI_MANAGER_MODEL", "gpt-5.6")
    worker_model: str = os.getenv("OPENAI_WORKER_MODEL", "gpt-5.6")
    image_model: str = os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-2")
    gemini_vision_model: str = os.getenv("GEMINI_VISION_MODEL", "gemini-3.6-flash")
    gemini_image_model: str = os.getenv("GEMINI_IMAGE_MODEL", "gemini-3-pro-image")
    image_provider: str = os.getenv("THUMBNAIL_IMAGE_PROVIDER", "auto")
    style_analyzer: str = os.getenv("THUMBNAIL_STYLE_ANALYZER", "auto")
    text_mode: str = os.getenv("THUMBNAIL_TEXT_MODE", "integrated_model_text")
    allow_live_validation: bool = _flag("ALLOW_LIVE_BUILD_VALIDATION")
    allow_public_live: bool = _flag("ALLOW_PUBLIC_LIVE_RUNS")
    demo_access_token: str | None = os.getenv("RELAYFORGE_DEMO_ACCESS_TOKEN")
    e2e_test_mode: bool = _flag("E2E_TEST_MODE")
    text_call_cap: int = _bounded_int("LIVE_BUILD_MAX_TEXT_CALLS", 28, 28, 1)
    image_call_cap: int = _bounded_int("LIVE_BUILD_MAX_IMAGE_CALLS", 2, 2, 1)
    max_concurrent_specialists: int = _bounded_int("MAX_CONCURRENT_SPECIALISTS", 3, 3, 1)


settings = Settings()

