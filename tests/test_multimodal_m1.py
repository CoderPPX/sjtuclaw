"""M1 multimodal input tests: UserMessage image fields, image validation,
adapter image blocks, ContextBuilder hydration, and AgentRuntime binding.

Plan (prompts/multimodal.md) test checklist items 1-6, 8 (input side).
"""

from __future__ import annotations

import base64
import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.attachments.Attachment import Attachment  # noqa: E402
from agent.attachments.ImageValidator import (  # noqa: E402
    ImageValidationError, isImageMime, validateImage,
)
from agent.context.ContextBuilder import ContextBuilder  # noqa: E402
from agent.context.RuntimeConfig import RuntimeConfig  # noqa: E402
from agent.documents.DocumentConfig import ImageConfig  # noqa: E402

# Minimal valid 1x1 PNG (correct magic bytes \x89PNG\r\n\x1a\n).
PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)








class ImageValidatorTest(unittest.TestCase):
    def test_valid_png_passes(self):
        validateImage(PNG_1X1, "image/png", ImageConfig())  # no raise

    def test_disallowed_mime_rejected(self):
        with self.assertRaises(ImageValidationError):
            validateImage(PNG_1X1, "image/svg+xml", ImageConfig())

    def test_magic_mismatch_rejected(self):
        with self.assertRaises(ImageValidationError):
            validateImage(b"not really a png", "image/png", ImageConfig())

    def test_too_large_rejected(self):
        cfg = ImageConfig(max_bytes=8)
        with self.assertRaises(ImageValidationError):
            validateImage(PNG_1X1, "image/png", cfg)

    def test_empty_rejected(self):
        with self.assertRaises(ImageValidationError):
            validateImage(b"", "image/png", ImageConfig())

    def test_is_image_mime(self):
        cfg = ImageConfig()
        self.assertTrue(isImageMime("image/png", cfg))
        self.assertFalse(isImageMime("application/pdf", cfg))










if __name__ == "__main__":
    unittest.main()
