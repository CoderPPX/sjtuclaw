"""Tests for the SJTU integrations config (agent/integrations/sjtu/SjtuConfig.py).

Covers:
  - loadSjtuConfig missing -> all sites disabled (defaults)
  - malformed JSON / non-object / wrong-typed subsection -> SjtuConfigError
  - valid full config -> per-site hasX flags
  - empty / YOUR_ placeholder keys -> not configured
  - saveSjtuConfig -> loadSjtuConfig round-trip

Runs with: python -m unittest tests.test_sjtu_config -v
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from agent.integrations.sjtu.SjtuConfig import (  # noqa: E402
    SjtuConfig,
    SjtuConfigError,
    loadSjtuConfig,
    saveSjtuConfig,
)


class SjtuConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._cwd = Path.cwd()
        os.chdir(self._tmp.name)

    def tearDown(self) -> None:
        os.chdir(self._cwd)
        self._tmp.cleanup()

    def _write(self, payload: object) -> None:
        config_dir = Path("config")
        config_dir.mkdir(exist_ok=True)
        (config_dir / "sjtu.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

    def test_missing_file_returns_defaults(self) -> None:
        config = loadSjtuConfig()
        self.assertIsInstance(config, SjtuConfig)
        self.assertFalse(config.hasJCourse)
        self.assertFalse(config.hasJwxt)
        self.assertFalse(config.hasIcourse)
        self.assertFalse(config.hasMysjtu)
        self.assertFalse(config.hasAny)

    def test_malformed_json_raises(self) -> None:
        config_dir = Path("config")
        config_dir.mkdir(exist_ok=True)
        (config_dir / "sjtu.json").write_text("{not json", encoding="utf-8")
        with self.assertRaises(SjtuConfigError):
            loadSjtuConfig()

    def test_non_object_raises(self) -> None:
        self._write([1, 2, 3])
        with self.assertRaises(SjtuConfigError):
            loadSjtuConfig()

    def test_wrong_typed_subsection_raises(self) -> None:
        self._write({"jcourse": "not-an-object"})
        with self.assertRaises(SjtuConfigError):
            loadSjtuConfig()

    def test_non_string_cookie_value_raises(self) -> None:
        self._write({"jwxt": {"cookies": {"JSESSIONID": 123}}})
        with self.assertRaises(SjtuConfigError):
            loadSjtuConfig()

    def test_valid_full_config_enables_all(self) -> None:
        self._write({
            "jcourse": {"base_url": "https://course.sjtu.plus", "api_key": "jc_test_123"},
            "jwxt": {"base_url": "https://i.sjtu.edu.cn", "cookies": {"JSESSIONID": "abc"}},
            "icourse": {"cookies": {
                "NTESSTUDYSI": "k1",
                "STUDY_INFO": "u1", "STUDY_SESS": "s1", "STUDY_PERSIST": "p1",
            }},
            "my_sjtu": {"enabled": True},
        })
        config = loadSjtuConfig()
        self.assertTrue(config.hasJCourse)
        self.assertTrue(config.hasJwxt)
        self.assertTrue(config.hasIcourse)
        self.assertTrue(config.hasMysjtu)
        self.assertTrue(config.hasAny)

    def test_placeholder_and_empty_not_configured(self) -> None:
        self._write({
            "jcourse": {"api_key": "YOUR_JC_API_KEY"},
            "jwxt": {"cookies": {}},
            "icourse": {"cookies": {"NTESSTUDYSI": "k"}},  # missing STUDY_* -> invalid
            "my_sjtu": {"enabled": False},
        })
        config = loadSjtuConfig()
        self.assertFalse(config.hasJCourse)
        self.assertFalse(config.hasJwxt)
        self.assertFalse(config.hasIcourse)
        self.assertFalse(config.hasMysjtu)
        self.assertFalse(config.hasAny)

    def test_base_url_trailing_slash_stripped(self) -> None:
        self._write({"jcourse": {"base_url": "https://course.sjtu.plus/", "api_key": "jc_x"}})
        config = loadSjtuConfig()
        self.assertEqual(config.jcourse.base_url, "https://course.sjtu.plus")

    def test_save_load_round_trip(self) -> None:
        config = SjtuConfig()
        config.jcourse.api_key = "jc_abc"
        config.jwxt.cookies = {"JSESSIONID": "sess-1"}
        saveSjtuConfig(config)
        reloaded = loadSjtuConfig()
        self.assertEqual(reloaded.jcourse.api_key, "jc_abc")
        self.assertEqual(reloaded.jwxt.cookies, {"JSESSIONID": "sess-1"})
        self.assertTrue(reloaded.hasJCourse)
        self.assertTrue(reloaded.hasJwxt)


if __name__ == "__main__":
    unittest.main()
