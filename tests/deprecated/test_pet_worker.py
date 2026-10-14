import unittest
class PetChatWorkerTest(unittest.TestCase):
    def test_worker_calls_pydantic_runner(self) -> None:
        from app.pet.PetApp import ChatWorker

        runner = mock.Mock()
        async def run_stream(*_args, **_kwargs):
            return "ok"
        runner.runStream = run_stream
        worker = ChatWorker("chat-1", "hello", runner)
        worker.run()
