"""Display descriptors preserve native content and stay independent of UI locale."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field
from pydantic_ai.messages import ModelResponse, TextPart

from agent.UserMessages import LocalizedText, errorDescriptor, messageDescriptor
from agent.approval.RiskHint import riskHint
from agent.conversations.HistoryCodec import historyFromJson, historyToJson, historyToMessages
from app.i18n.Catalog import renderMessage
from app.runtime.commands.CommandModels import CommandOutcome
from app.runtime.commands.CommandRegistry import CommandRegistry
from app.runtime.commands.MemoryCommands import buildMemoryCommands
from app.runtime.commands.SkillCommands import buildSkillCommands
from gateway.Errors import installErrorHandlers
from gateway.GatewayServer import _serializeEvent
from agent.runtime.StreamEvents import ApprovalRequiredEvent


class _ValidationInput(BaseModel):
    max_tokens: int = Field(ge=1)


def test_http_errors_are_locale_independent_and_do_not_echo_validation_input() -> None:
    app = FastAPI()
    installErrorHandlers(app)

    @app.get('/known')
    async def known() -> None:
        try:
            raise ValueError(LocalizedText('errors.titleUsed','unchanged diagnostic'))
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @app.get('/unknown')
    async def unknown() -> None:
        raise HTTPException(500, 'unknown synthetic SDK error')

    @app.post('/validate')
    async def validate(body: _ValidationInput) -> dict:
        return body.model_dump()

    with TestClient(app) as client:
        en = client.get('/known',headers={'accept-language':'en'}).json()
        cn = client.get('/known',headers={'accept-language':'zh-CN'}).json()
        assert en == cn
        assert en['detail'] == 'unchanged diagnostic'
        assert en['code'] == 'errors.titleUsed'
        assert renderMessage(en,'zh_CN') == '标题已被使用。'
        assert 'code' not in client.get('/unknown').json()
        response = client.post('/validate',json={'max_tokens':'synthetic-private-input'})
        assert response.status_code == 422
        assert 'synthetic-private-input' not in response.text
        assert '最大输出' in renderMessage(response.json(),'zh_CN')


def test_history_error_metadata_roundtrips_without_translating_native_text() -> None:
    raw = 'synthetic technical diagnostic; keep unchanged'
    history = [ModelResponse(parts=[TextPart(raw)],metadata={'error':True,'error_ui':{'code':'errors.runLimit','params':{}}})]
    restored = historyFromJson(historyToJson(history))
    projected = historyToMessages(restored)
    assert restored[0].parts[0].content == raw
    assert projected[0]['content'] == raw
    assert renderMessage(projected[0]['ui_message'],'zh_TW') == '已達本輪限制，可繼續傳送訊息。'
    ordinary = historyToMessages([ModelResponse(parts=[TextPart('errors.runLimit')])])
    assert 'ui_message' not in ordinary[0]
    assert ordinary[0]['content'] == 'errors.runLimit'


def test_command_shell_is_localized_but_names_content_and_ids_remain_data() -> None:
    memory = SimpleNamespace(name='New Chat',memoryId='synthetic-id',content='Copied / 记忆原文')
    commands = CommandRegistry()
    commands.registerAll(buildMemoryCommands(SimpleNamespace(list=lambda:[memory])))
    result = commands.dispatch('/memory list').toDict()['result']
    assert result['title'] == 'Memories (1)'
    assert renderMessage(result['title_ui'],'zh_CN') == '记忆（1）'
    assert result['lines'] == ['New Chat  synthetic-id  Copied / 记忆原文']
    assert not result.get('lines_ui')
    completion = commands.complete('/').toDict()
    assert any(item.get('detail_ui') for item in completion['items'])
    assert all(item['insert'].isascii() for item in completion['items'])


def test_nested_resource_counts_keep_the_compact_single_row() -> None:
    skill=SimpleNamespace(name='synthetic',display_name='Raw name',short_description='Raw description',
        description='',instructions='',resources=['a','b'],scripts=['s'],references=[],assets=[],checklists=[])
    commands=CommandRegistry()
    commands.registerAll(buildSkillCommands(SimpleNamespace(get=lambda name:skill),None))
    result=commands.dispatch('/skill show synthetic').toDict()['result']
    assert result['lines'][-1] == 'Resources: 2 · Scripts: 1'
    assert renderMessage(result['lines_ui'][-1],'zh_TW') == '資源：2 · 指令稿：1'
    assert result['lines'][:2] == ['Raw name','Raw description']


def test_risk_messages_and_unknown_error_fallback_do_not_use_english_matching() -> None:
    hint=riskHint('run_command',{'command':'rm -rf /synthetic'})
    event=_serializeEvent(ApprovalRequiredEvent('synthetic','run_command',{},hint))
    assert event['risk_hint'] == 'recursive delete (rm -rf) - irreversible'
    assert '遞迴刪除' in renderMessage(event['risk_hint_ui'],'zh_TW')
    assert errorDescriptor(ValueError('Title is already in use'))['code'] == 'errors.requestFailed'
    assert errorDescriptor(httpx.ReadTimeout('synthetic'))['code'] == 'errors.timeout'
    assert errorDescriptor(ValueError(LocalizedText('errors.titleUsed','any other diagnostic')))['code'] == 'errors.titleUsed'


def test_every_explicit_python_message_key_is_declared() -> None:
    import ast
    root=Path(__file__).resolve().parent.parent
    keys=set(json.loads((root/'app/i18n/locales/en.json').read_text()))
    for directory in ['agent','gateway','app/runtime','app/webgui']:
        for path in (root/directory).rglob('*.py'):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=='LocalizedText' and node.args and isinstance(node.args[0],ast.Constant):
                    assert node.args[0].value in keys,(path,node.lineno,node.args[0].value)
