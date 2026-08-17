import unittest

from app.cli.App import SjtuclawApp


class _Runner:
    def __init__(self) -> None:
        self.aborted: list[str] = []

    def abort(self, _owner_type: str, owner_id: str) -> None:
        self.aborted.append(owner_id)


class _ApprovalManager:
    permission_mode = "ask"


class _Conversation:
    def __init__(self) -> None:
        self.system: list[str] = []

    def add_system(self, text: str) -> None:
        self.system.append(text)


class _CliApp(SjtuclawApp):
    def __init__(self, runner: _Runner) -> None:
        self._fake_conversation = _Conversation()
        self.exited = False
        super().__init__(
            session_id="sid",
            workspace="/tmp",
            runtime_bundle={
                "pydantic_runner": runner,
                "session_manager": object(),
                "approval_manager": _ApprovalManager(),
                "command_registry": object(),
                "intent_executor": object(),
            },
        )

    @property
    def conversation(self) -> _Conversation:
        return self._fake_conversation

    def _refresh_status(self) -> None:
        pass

    def exit(self, *args, **kwargs) -> None:
        self.exited = True


class CliAbortTest(unittest.TestCase):
    def test_ctrl_c_aborts_running_chat_first(self) -> None:
        runner = _Runner()
        app = _CliApp(runner)
        app._chat_running = True

        app.action_quit()

        self.assertEqual(runner.aborted, ["sid"])
        self.assertFalse(app.exited)
        self.assertTrue(app._abort_requested)
        self.assertEqual(app._status, "aborting")
        self.assertIn("Abort requested", app.conversation.system[-1])

    def test_second_ctrl_c_exits_while_abort_is_pending(self) -> None:
        runner = _Runner()
        app = _CliApp(runner)
        app._chat_running = True

        app.action_quit()
        app.action_quit()

        self.assertEqual(runner.aborted, ["sid"])
        self.assertTrue(app.exited)

    def test_stale_second_ctrl_c_requests_abort_again(self) -> None:
        runner = _Runner()
        app = _CliApp(runner)
        app._chat_running = True

        app.action_quit()
        app._last_ctrl_c_at -= app._ctrl_c_exit_window + 0.1
        app.action_quit()

        self.assertEqual(runner.aborted, ["sid", "sid"])
        self.assertFalse(app.exited)

    def test_ctrl_c_exits_when_no_chat_is_running(self) -> None:
        runner = _Runner()
        app = _CliApp(runner)

        app.action_quit()

        self.assertEqual(runner.aborted, [])
        self.assertTrue(app.exited)


if __name__ == "__main__":
    unittest.main()
