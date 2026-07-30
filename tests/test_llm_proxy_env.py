"""Proxy environment compatibility during provider SDK initialization."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from agent.providers.ProxyEnvironment import compatibleProxyEnvironment


class LlmProxyEnvironmentTest(unittest.TestCase):
    def test_unsupported_socks_proxy_is_ignored_and_restored(self):
        proxy = "socks://127.0.0.1:7897/"
        with (
            patch.dict(os.environ, {"ALL_PROXY": proxy}, clear=True),
            patch("agent.providers.ProxyEnvironment.find_spec", return_value=None),
        ):
            with self.assertWarnsRegex(RuntimeWarning, "Ignoring unsupported socks"):
                with compatibleProxyEnvironment():
                    self.assertNotIn("ALL_PROXY", os.environ)
            self.assertEqual(os.environ["ALL_PROXY"], proxy)

    def test_socks_proxy_is_normalized_when_support_is_installed(self):
        proxy = "socks://127.0.0.1:7897/"
        with (
            patch.dict(os.environ, {"all_proxy": proxy}, clear=True),
            patch("agent.providers.ProxyEnvironment.find_spec", return_value=object()),
        ):
            with compatibleProxyEnvironment():
                self.assertEqual(
                    os.environ["all_proxy"],
                    "socks5://127.0.0.1:7897/",
                )
            self.assertEqual(os.environ["all_proxy"], proxy)

    def test_http_proxy_is_left_unchanged(self):
        proxy = "http://127.0.0.1:7897/"
        with patch.dict(os.environ, {"HTTPS_PROXY": proxy}, clear=True):
            with compatibleProxyEnvironment():
                self.assertEqual(os.environ["HTTPS_PROXY"], proxy)
            self.assertEqual(os.environ["HTTPS_PROXY"], proxy)


if __name__ == "__main__":
    unittest.main()
