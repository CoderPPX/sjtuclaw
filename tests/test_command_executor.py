import asyncio
import os
from pathlib import Path
import sys
import tempfile
import unittest
from agent.shell.CommandExecutor import CommandExecutor
from agent.runtime.ToolResultPolicy import serialize
from agent.workspace.PathResolver import PathResolver, PathResolverError


class CommandExecutorTest(unittest.IsolatedAsyncioTestCase):
    async def test_stateless_environment_cwd_and_nonzero_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            executor=CommandExecutor();options=executor.options('sh')
            first=await executor.executeShell('export SJTU_TEST=changed; cd /; printf before; exit 7',Path(tmp),options,3)
            self.assertEqual(first['content']['exit_code'],7)
            second=await executor.executeShell('printf "%s" "${SJTU_TEST-unset}"; pwd',Path(tmp),options,3)
            self.assertEqual(second['content']['stdout'],'unset'+str(Path(tmp).resolve())+'\n')

    async def test_timeout_preserves_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            executor=CommandExecutor()
            result=await asyncio.wait_for(executor.executeShell('printf before; sleep 30 & wait',Path(tmp),executor.options('sh'),1),5)
            self.assertEqual(result['content']['status'],'timed_out')
            self.assertEqual(result['content']['stdout'],'before')

    async def test_simultaneous_streams_utf8_no_newline_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            result=await CommandExecutor().executeArgv([sys.executable,'-c',"import sys; sys.stdout.write('界'*100000);sys.stderr.write('error'*100000)"],Path(tmp),5)
            self.assertTrue(result['truncated'])
            self.assertLessEqual(len(serialize(result['content'])),20000)
            self.assertTrue(result['content']['stdout'].startswith('界'))

    async def test_parent_exit_with_child_pipe_is_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            executor=CommandExecutor()
            result=await asyncio.wait_for(executor.executeShell('sleep 30 & printf done',Path(tmp),executor.options('sh'),3),5)
            self.assertEqual(result['content']['stdout'],'done')

    def test_path_mode_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'workspace';root.mkdir();(root/'src').mkdir()
            resolver=PathResolver(root)
            self.assertEqual(resolver.resolve('src/..'),root)
            self.assertEqual(resolver.resolve(str(root)),root)
            for value in ('..',str(root.parent)):
                with self.assertRaises(PathResolverError):resolver.resolve(value)
                self.assertEqual(resolver.resolve(value,allow_external=True),root.parent)
            (root/'link').symlink_to(root.parent,target_is_directory=True)
            with self.assertRaises(PathResolverError):resolver.resolve('link')
