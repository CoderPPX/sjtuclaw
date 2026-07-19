"""Image-input validation for multimodal requests (plan §4.9).

Validates MIME allow-list, size cap, and magic-byte/MIME consistency before an
image is hydrated into a UserMessage. SVG/PDF/arbitrary binaries must NOT be
disguised as image blocks. Returns nothing on success; raises on violation.
"""

from __future__ import annotations

from agent.documents.DocumentConfig import ImageConfig


class ImageValidationError(Exception):
    """Raised when an image fails validation."""


# Magic-byte signatures per allowed MIME. WebP is checked specially (RIFF..WEBP).
_MAGIC: dict[str, tuple[bytes, ...]] = {
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
    "image/gif": (b"GIF87a", b"GIF89a"),
    "image/webp": (),  # handled by _checkMagic
}


def isImageMime(mime_type: str, config: ImageConfig) -> bool:
    """True if *mime_type* is an allowed image MIME for multimodal input."""
    return mime_type in config.allowed_mime


def validateImage(data: bytes, mime_type: str, config: ImageConfig) -> None:
    """Validate image bytes against MIME allow-list, size cap, and magic bytes.

    Raises ImageValidationError on any violation. Returns None on success.
    """
    if mime_type not in config.allowed_mime:
        raise ImageValidationError(f"Image MIME not allowed: {mime_type}")
    if not data:
        raise ImageValidationError("Empty image data")
    if len(data) > config.max_bytes:
        raise ImageValidationError(
            f"Image too large: {len(data)} bytes > {config.max_bytes}"
        )
    _checkMagic(data, mime_type)


def _checkMagic(data: bytes, mime_type: str) -> None:
    if mime_type == "image/webp":
        if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
            raise ImageValidationError("WebP magic mismatch (expected RIFF....WEBP)")
        return
    sigs = _MAGIC.get(mime_type, ())
    if sigs and not any(data.startswith(s) for s in sigs):
        raise ImageValidationError(f"{mime_type} magic-byte mismatch")
