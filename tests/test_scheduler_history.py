"""Native scheduler lifecycle, history and event-loop affinity."""
import asyncio
from pathlib import Path
import tempfile
import unittest
import uuid
from types import SimpleNamespace
from datetime import datetime, timezone
from unittest.mock import patch
from agent.runtime.RunRegistry import OwnerBusyError
from agent.runtime.StreamEvents import RunActivityEvent
from agent.scheduler.SchedulerManager import SchedulerManager
from agent.scheduler.SchedulerTask import SchedulerTask

class _Owners:
    def loadOrGet(self, owner_id):
        return object()

class _Runner:
    def __init__(self, reply='ok', error=None, final_status='completed'):
        self.reply=reply;self.error=error;self.loop=None;self.final_status=final_status
        self.started=asyncio.Event();self.release=asyncio.Event()
        self.release.set()
    def createRun(self, owner_type, owner_id):
        return SimpleNamespace(status='starting',run_id=str(uuid.uuid4()))
    async def runStream(self, owner_type, owner_id, prompt, **kwargs):
        if kwargs.get('on_event'):
            kwargs['on_event'](RunActivityEvent('synthetic-run','start',datetime.now(timezone.utc).isoformat()))
        self.loop=asyncio.get_running_loop();self.started.set()
        await self.release.wait()
        if self.error:raise self.error
        kwargs['run_handle'].status=self.final_status
        return self.reply

class SchedulerHistoryTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
    async def asyncTearDown(self):
        self.tmp.cleanup()
    def manager(self, runner):
        return SchedulerManager(runner,_Owners(),tasks_dir=self.root)
    def task(self):
        task = SchedulerTask(session_id='s1',name='test',prompt='request',cron_expression='*/5 * * * *')
        from agent.scheduler.SchedulerStore import SchedulerStore
        SchedulerStore(self.root).save(task)
        return task
    async def waitRuns(self, manager, task):
        for _ in range(100):
            rows=manager.listRuns(task.taskId)
            if rows:return rows
            await asyncio.sleep(.01)
        self.fail('scheduler did not finish')
    async def test_failed_run_records_status_and_error(self):
        manager=self.manager(_Runner(error=RuntimeError('boom')));task=self.task()
        manager.bindEventLoop(asyncio.get_running_loop())
        manager._handleTrigger(task)
        rows=await self.waitRuns(manager,task)
        self.assertEqual((task.status,rows[0]['error']),('failed','boom'))
        manager.deleteTask(task.taskId)
        self.assertEqual(manager.getTask(task.taskId).status,'canceled')
        self.assertEqual(len(manager.listRuns(task.taskId)),1)
        manager.unbindEventLoop(asyncio.get_running_loop())
    async def test_completed_run_records_reply(self):
        manager=self.manager(_Runner());task=self.task()
        manager.bindEventLoop(asyncio.get_running_loop());manager._handleTrigger(task)
        rows=await self.waitRuns(manager,task)
        self.assertEqual((task.status,rows[0]['reply']),('completed','ok'))
        manager.unbindEventLoop(asyncio.get_running_loop())
    async def test_fire_before_binding_queues_then_runs_on_backend_loop(self):
        runner=_Runner();runner.release.clear();manager=self.manager(runner);task=self.task()
        manager._handleTrigger(task);self.assertEqual(task.status,'queued')
        loop=asyncio.get_running_loop();manager.bindEventLoop(loop)
        await asyncio.wait_for(runner.started.wait(),2)
        self.assertIs(runner.loop,loop);self.assertEqual(task.status,'running')
        runner.release.set();await self.waitRuns(manager,task)
        manager.unbindEventLoop(loop)
    async def test_owner_cleanup_removes_task_and_history(self):
        manager=self.manager(_Runner());task=self.task()
        manager.bindEventLoop(asyncio.get_running_loop());manager._handleTrigger(task)
        await self.waitRuns(manager,task);manager.deleteForSession('s1')
        self.assertIsNone(manager.getTask(task.taskId));self.assertEqual(manager.listRuns(task.taskId),[])
        manager.unbindEventLoop(asyncio.get_running_loop())
    async def test_cancelled_run_is_recorded_with_the_task_spelling(self):
        # ConversationRunner reports runs as "cancelled"; a task stores "canceled".
        manager=self.manager(_Runner(final_status='cancelled'));task=self.task()
        manager.bindEventLoop(asyncio.get_running_loop());manager._handleTrigger(task)
        rows=await self.waitRuns(manager,task)
        self.assertEqual((task.status,rows[0]['status']),('canceled','canceled'))
        manager.deleteTask(task.taskId)
        self.assertEqual(manager.getTask(task.taskId).status,'canceled')
        manager.unbindEventLoop(asyncio.get_running_loop())
    async def test_task_that_never_gets_admitted_is_recorded_as_failed(self):
        class BusyRunner(_Runner):
            async def runStream(self, *args, **kwargs):
                raise OwnerBusyError("owner is busy")
        manager=self.manager(BusyRunner());task=self.task()
        with patch("agent.scheduler.SchedulerManager.ADMISSION_WAIT_SECONDS", 0):
            await manager._runPydanticTrigger(task)
        rows=manager.listRuns(task.taskId)
        self.assertEqual((task.status,len(rows)),('failed',1))
        self.assertIn('minutes',rows[0]['error'])
        self.assertEqual(rows[0]['error_ui']['code'],'errors.scheduleBusy')
    async def test_task_status_round_trip(self):
        task=self.task();task.status='running'
        self.assertEqual(SchedulerTask.fromDict(task.toDict()).status,'running')
    async def test_restart_resets_tasks_left_queued_or_running(self):
        # A crash mid-flight leaves the row queued/running; restore must not
        # present phantom activity or block the next fire.
        from agent.scheduler.SchedulerStore import SchedulerStore
        for stale in ('queued','running'):
            with self.subTest(stale=stale):
                task=SchedulerTask(session_id='s1',name='stale',prompt='p',cron_expression='*/5 * * * *',status=stale)
                SchedulerStore(self.root).save(task)
                manager=self.manager(_Runner())
                loaded=manager.getTask(task.taskId)
                self.assertIsNotNone(loaded)
                self.assertEqual(loaded.status,'waiting')
                self.assertEqual(SchedulerStore(self.root).load(task.taskId).status,'waiting')
