from __future__ import annotations

import secrets
import time


def opaque_id(prefix: str) -> str:
    millis = int(time.time() * 1000)
    return f"{prefix}_{millis:013x}{secrets.token_hex(6)}"

