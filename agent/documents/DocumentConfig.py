"""Document / multimodal configuration for master.

Loaded from ``config/documents.json`` (gitignored; copy ``documents.example.json``).
Covers image-input limits (M1), PDF parse limits, vision OCR, and preview cache.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json


DOCUMENTS_CONFIG_PATH = Path("config/documents.json")

_DEFAULT_ALLOWED_IMAGE_MIME: tuple[str, ...] = (
    "image/jpeg", "image/png", "image/gif", "image/webp",
)


class DocumentConfigError(Exception):
    """Raised when the documents config is missing or invalid."""


@dataclass
class ImageConfig:
    max_bytes: int = 8 * 1024 * 1024
    allowed_mime: tuple[str, ...] = _DEFAULT_ALLOWED_IMAGE_MIME


@dataclass
class ParseConfig:
    method: str = "auto"  # "local" | "multimodal" | "auto"
    max_pages: int = 200
    max_chars: int = 200000
    max_table_rows: int = 200


@dataclass
class VisionConfig:
    max_tokens: int = 65536
    scale: float = 2.0


@dataclass
class PreviewConfig:
    cache_dir: str = "data/document_previews"
    max_workers: int = 2


@dataclass
class DocumentConfig:
    parse: ParseConfig = field(default_factory=ParseConfig)
    vision: VisionConfig = field(default_factory=VisionConfig)
    preview: PreviewConfig = field(default_factory=PreviewConfig)
    image: ImageConfig = field(default_factory=ImageConfig)


def loadDocumentConfig() -> DocumentConfig:
    """Load config/documents.json. Raises DocumentConfigError if missing/invalid."""
    if not DOCUMENTS_CONFIG_PATH.exists():
        raise DocumentConfigError(
            f"{DOCUMENTS_CONFIG_PATH} not found; copy config/documents.example.json"
        )
    try:
        raw = json.loads(DOCUMENTS_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise DocumentConfigError(f"Failed to read documents config: {e}") from e
    if not isinstance(raw, dict):
        raise DocumentConfigError("documents config must be a JSON object")

    img_raw = raw.get("image", {}) or {}
    allowed = tuple(img_raw.get("allowed_mime", _DEFAULT_ALLOWED_IMAGE_MIME))
    image = ImageConfig(
        max_bytes=int(img_raw.get("max_bytes", 8 * 1024 * 1024)),
        allowed_mime=allowed,
    )
    parse_raw = raw.get("parse", {}) or {}
    parse = ParseConfig(
        method=str(parse_raw.get("method", "auto")),
        max_pages=int(parse_raw.get("max_pages", 200)),
        max_chars=int(parse_raw.get("max_chars", 200000)),
        max_table_rows=int(parse_raw.get("max_table_rows", 200)),
    )
    vis_raw = raw.get("vision", {}) or {}
    vision = VisionConfig(
        max_tokens=int(vis_raw.get("max_tokens", 65536)),
        scale=float(vis_raw.get("scale", 2.0)),
    )
    prev_raw = raw.get("preview", {}) or {}
    preview = PreviewConfig(
        cache_dir=str(prev_raw.get("cache_dir", "data/document_previews")),
        max_workers=int(prev_raw.get("max_workers", 2)),
    )
    return DocumentConfig(parse=parse, vision=vision, preview=preview, image=image)
