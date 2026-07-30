"""CLI startup behavior when no session is selected."""

from __future__ import annotations

import sys
import unittest
from unittest.mock import patch

import app.cli.__main__ as cli_main


class CliStartupTest(unittest.TestCase):
    def test_startup_does_not_create_or_select_a_session(self):
        with (
            patch.object(cli_main, "buildRuntime") as build_runtime,
            patch.object(cli_main, "build_bundle", return_value={"bundle": True}),
            patch.object(cli_main, "SjtuclawApp") as app_class,
            patch.object(sys, "argv", ["sjtuclaw-cli"]),
        ):
            result = cli_main.main()

        self.assertEqual(result, 0)
        build_runtime.assert_called_once_with(interactive=False)
        app_class.assert_called_once()
        kwargs = app_class.call_args.kwargs
        self.assertEqual(kwargs["session_id"], "")
        self.assertEqual(kwargs["default_session_name"], "CLI")
        app_class.return_value.run.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
