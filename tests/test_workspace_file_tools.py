"""File tool contracts: bounded continuation, original-snapshot edits and approvals."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from pydantic_ai import ApprovalRequired, ToolFailed
from agent.approval.PermissionPolicy import PermissionPolicy
from agent.conversations.Conversation import ConversationRecord
from agent.runtime.RunDeps import PydanticRunDeps
from agent.runtime.ToolResultPolicy import normalizeResult, serialize
from agent.tools.AsyncWorkspaceToolset import buildAsyncWorkspaceToolset
from agent.workspace.FileOperations import FileOperationError, Replacement, atomicWrite, prepareEdit, readFile
from agent.workspace.WorkspaceManager import WorkspaceManager


class WorkspaceFileOperationsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "file.txt"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_read_range_keeps_text_and_provides_continuation(self) -> None:
        self.path.write_bytes(b"\xef\xbb\xbfalpha\r\nbeta\r\ngamma")
        result = readFile(self.path, 1, 2)
        self.assertFalse(result["truncated"])
        self.assertEqual(result["content"]["text"], "alpha\r\nbeta\r\n")
        self.assertEqual(result["content"]["next_offset"], 3)
        tail = readFile(self.path, 3, None)["content"]
        self.assertEqual(tail["text"], "gamma")
        self.assertTrue(tail["eof"])
        self.assertIsNone(tail["next_offset"])

    def test_budget_stops_on_whole_lines_and_survives_result_policy(self) -> None:
        lines = ['界"\\' * 100 + '\n'] * 100
        self.path.write_text(''.join(lines), encoding='utf-8')
        result = readFile(self.path, 1, None)
        self.assertTrue(result["truncated"])
        self.assertEqual(normalizeResult(result), result)
        self.assertLessEqual(len(serialize(result["content"])), 20000)
        content = result["content"]
        self.assertEqual(content["text"], ''.join(lines[:content["end_line"]]))
        tail = readFile(self.path, content["next_offset"], 1)["content"]
        self.assertEqual(tail["text"], lines[0])

    def test_empty_invalid_binary_and_long_line(self) -> None:
        self.path.write_bytes(b'')
        self.assertTrue(readFile(self.path, 1, None)["content"]["eof"])
        with self.assertRaises(FileOperationError): readFile(self.path, 2, None)
        for content in (b'a\0b', b'\xff'):
            self.path.write_bytes(content)
            with self.assertRaises((FileOperationError, UnicodeError)): readFile(self.path, 1, None)
        self.path.write_text('x' * 25000, encoding='utf-8')
        with self.assertRaisesRegex(FileOperationError, 'Line 1'): readFile(self.path, 1, None)
        self.path.write_text('x' * 50000 + '\ntail', encoding='utf-8')
        self.assertEqual(readFile(self.path, 2, None)['content']['text'], 'tail')

    def test_batch_matches_original_and_preserves_bom_and_crlf(self) -> None:
        source = b'\xef\xbb\xbfA\r\nB\r\n'
        content, diff = prepareEdit(source, [Replacement(old_text='A', new_text='B'), Replacement(old_text='B', new_text='C\nD')])
        self.assertEqual(content, b'\xef\xbb\xbfB\r\nC\r\nD\r\n')
        self.assertIn('-A', diff)
        self.assertIn('+D', diff)

    def test_disjoint_edits_preserve_mixed_endings_and_tabs(self) -> None:
        content, _ = prepareEdit(b'A\r\n\tB\nC\r\n', [Replacement(old_text='B', new_text='D')])
        self.assertEqual(content, b'A\r\n\tD\nC\r\n')

    def test_invalid_batch_does_not_modify_file(self) -> None:
        self.path.write_text('alpha beta', encoding='utf-8')
        for edits in ([Replacement(old_text='alpha', new_text='A'), Replacement(old_text='missing', new_text='B')],
                      [Replacement(old_text='alpha', new_text='A'), Replacement(old_text='pha', new_text='B')]):
            with self.assertRaises(FileOperationError): prepareEdit(self.path.read_bytes(), edits)
            self.assertEqual(self.path.read_text(), 'alpha beta')
        with self.assertRaisesRegex(FileOperationError, 'multiple'):
            prepareEdit(b'aaa', [Replacement(old_text='aa', new_text='b')])
        content, _ = prepareEdit(b'alpha beta', [Replacement(old_text='alpha ', new_text='')])
        self.assertEqual(content, b'beta')
        with self.assertRaises(FileOperationError): prepareEdit(None, [Replacement(old_text='x', new_text='y')])

    def test_atomic_write_rejects_stale_source_and_preserves_permissions(self) -> None:
        self.path.write_bytes(b'old')
        if os.name != 'nt': self.path.chmod(0o755)
        atomicWrite(self.path, b'new', b'old')
        if os.name != 'nt': self.assertEqual(self.path.stat().st_mode & 0o777, 0o755)
        with self.assertRaises(FileOperationError): atomicWrite(self.path, b'wrong', b'old')
        self.assertEqual(self.path.read_bytes(), b'new')
        with self.assertRaises(FileOperationError): atomicWrite(self.path, b'wrong', None)


class WorkspaceFileToolTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.manager = WorkspaceManager()
        self.manager.ensureBound('session', str(self.root))
        self.owner = ConversationRecord(owner_type='session', owner_id='session', title='test', workspace_path=str(self.root))
        self.deps = PydanticRunDeps(owner_id='session', owner_type='session', owner=self.owner,
            workspace_manager=self.manager, permission_policy=PermissionPolicy())
        self.tools = buildAsyncWorkspaceToolset().tools
        self.ctx = SimpleNamespace(deps=self.deps, tool_call_id='write-1', tool_call_approved=False)

    async def asyncTearDown(self) -> None:
        self.tmp.cleanup()

    async def test_schema_has_no_retired_tools_or_edit_fields(self) -> None:
        self.assertTrue({'read_file','write_file','edit_file','run_command'} <= self.tools.keys())
        self.assertFalse({'list_dir','search_file','create_file','overwrite_file'} & self.tools.keys())
        self.assertEqual(set(self.tools['edit_file'].function_schema.json_schema['properties']), {'path','edits'})
        self.assertEqual(set(self.tools['read_file'].function_schema.json_schema['properties']), {'path','offset','limit'})

    async def test_approval_shows_operation_and_rejects_changed_file(self) -> None:
        function = self.tools['write_file'].function
        with self.assertRaises(ApprovalRequired) as pending:
            await function(self.ctx, 'nested/new.txt', 'new')
        args = pending.exception.metadata['arguments']
        self.assertEqual(args['operation'], 'create')
        self.assertEqual(args['content'], 'new')
        (self.root/'nested').mkdir()
        (self.root/'nested/new.txt').write_text('external', encoding='utf-8')
        self.ctx.tool_call_approved = True
        with self.assertRaisesRegex(ToolFailed, 'awaiting approval'):
            await function(self.ctx, 'nested/new.txt', 'new')
        self.assertEqual((self.root/'nested/new.txt').read_text(), 'external')

    async def test_create_overwrite_and_batch_edit(self) -> None:
        self.owner.approval_mode = 'full'
        write = self.tools['write_file'].function
        self.assertEqual((await write(self.ctx, 'nested/new.txt', 'A B'))['operation'], 'create')
        self.assertEqual((await write(self.ctx, 'nested/new.txt', 'A B C'))['operation'], 'overwrite')
        result = await self.tools['edit_file'].function(self.ctx, 'nested/new.txt',
            [Replacement(old_text='A', new_text='B'), Replacement(old_text='B', new_text='D')])
        self.assertEqual(result['content']['replacements'], 2)
        self.assertEqual((self.root/'nested/new.txt').read_text(), 'B D C')

    async def test_workspace_escape_stays_denied(self) -> None:
        with self.assertRaises(ToolFailed):
            await self.tools['write_file'].function(self.ctx, '../outside.txt', 'bad')
