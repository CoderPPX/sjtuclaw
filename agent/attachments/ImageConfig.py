"""Image input resource limits."""
from dataclasses import dataclass

@dataclass
class ImageConfig:
    max_bytes: int = 8 * 1024 * 1024
    allowed_mime: tuple[str, ...] = ("image/jpeg", "image/png", "image/gif", "image/webp")
