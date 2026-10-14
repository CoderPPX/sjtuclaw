"""M3 model-generated image tests: extraction, persistence, event serialization."""

from __future__ import annotations

import base64
import sys
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.attachments.Attachment import Attachment, SOURCE_MODEL_GENERATED  # noqa: E402
from agent.context.ContextBuilder import ContextBuilder  # noqa: E402
from agent.context.RuntimeConfig import RuntimeConfig  # noqa: E402
from agent.documents.DocumentConfig import ImageConfig  # noqa: E402
from agent.runtime.StreamEvents import ImageEvent  # noqa: E402
from gateway.GatewayServer import _serializeEvent  # noqa: E402

PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)












class ImageEventSerializationTest(unittest.TestCase):
    def test_serialize(self):
        ev = ImageEvent(attachment_id="a1", filename="generated_1.png", mime_type="image/png")
        d = _serializeEvent(ev)
        self.assertEqual(d["type"], "image")
        self.assertEqual(d["attachment_id"], "a1")
        self.assertEqual(d["filename"], "generated_1.png")
        self.assertEqual(d["mime_type"], "image/png")


if __name__ == "__main__":
    unittest.main()
