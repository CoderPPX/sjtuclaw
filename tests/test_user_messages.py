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
        assert en['message'] == 'HTTP 409 · unchanged diagnostic'
        assert 'unchanged diagnostic' in en['detail']
        assert en['code'] == 'errors.titleUsed'
        assert renderMessage(en,'zh_CN') == '标题已被使用。'
        assert client.get('/unknown').json()['message'] == 'HTTP 500 · unknown synthetic SDK error'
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


def test_unknown_error_details_extract_nested_provider_reason_and_redact_credentials() -> None:
    from agent.UserMessages import redactError
    from pydantic_ai.exceptions import ModelHTTPError
    error = ModelHTTPError(502, 'synthetic-model', body={'error': {'message':
        'ProviderException - {"error":{"message":"Unexpected upstream failure","type":"synthetic"}}'}})
    descriptor = errorDescriptor(error, 'errors.agentFailed')
    assert descriptor['code'] == 'errors.agentFailed'
    assert descriptor['message'] == 'HTTP 502 · Unexpected upstream failure'
    assert 'synthetic-model' in descriptor['detail']
    assert errorDescriptor(RuntimeError())['message'] == 'RuntimeError'
    raw = '\n'.join([
        'reason remains visible',
        '{"api_key":"synthetic-secret", "Cookie":"sid=synthetic-session"}',
        'Authorization: Bearer synthetic-authorization',
        'Cookie: sid=synthetic-cookie; other=synthetic-other',
        'https://synthetic-user:synthetic-password@example.org/?token=synthetic-token&other=public',
        'api_key=synthetic-key sk-synthetic-key',
        'api_key="synthetic-quoted-secret with spaces"',
        r'{\"api_key\":\"synthetic-escaped-secret\"}',
    ])
    safe = redactError(raw)
    for secret in ('synthetic-secret', 'synthetic-session', 'synthetic-authorization', 'synthetic-cookie',
                   'synthetic-other', 'synthetic-user', 'synthetic-password', 'synthetic-token', 'synthetic-key',
                   'synthetic-quoted-secret', 'synthetic-escaped-secret'):
        assert secret not in safe
    assert 'reason remains visible' in safe and 'other=public' in safe
    request = httpx.Request('GET', 'https://example.test')
    response = httpx.Response(502, request=request, json={'error':{'message':'Synthetic HTTP failure'}})
    error = httpx.HTTPStatusError('Generic HTTP exception', request=request, response=response)
    assert errorDescriptor(error)['message'] == 'HTTP 502 · Synthetic HTTP failure'


def test_http_unknown_exceptions_are_displayable_and_balance_is_classified() -> None:
    from pydantic_ai.exceptions import ModelHTTPError
    app = FastAPI()
    installErrorHandlers(app)

    @app.get('/unexpected')
    async def unexpected() -> None:
        raise RuntimeError('Synthetic failure api_key=synthetic-secret')

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get('/unexpected')
        assert response.status_code == 500
        body = response.json()
        assert body['code'] == 'errors.requestFailed'
        assert body['message'] == 'Synthetic failure api_key=[redacted]'
        assert 'synthetic-secret' not in response.text
        assert renderMessage(body, 'en') == body['message']
    balance = errorDescriptor(ModelHTTPError(402, 'synthetic', body={'error':{'message':'Insufficient account balance'}}))
    assert balance['code'] == 'errors.modelBalance'
    assert balance['message'] == 'HTTP 402 · Insufficient account balance'
    assert renderMessage(balance, 'zh_CN') == '模型服务余额不足。'


def test_legacy_unknown_history_exposes_reason_without_changing_native_history() -> None:
    raw = 'synthetic reason api_key=synthetic-secret'
    history = [ModelResponse(parts=[TextPart(raw)], metadata={
        'error':True, 'error_ui':{'code':'errors.agentFailed','params':{}}})]
    row = historyToMessages(history)[0]
    assert row['content'] == 'synthetic reason api_key=[redacted]'
    assert renderMessage(row['ui_message'], 'en', row['content']) == row['content']
    assert history[0].parts[0].content == raw


def test_scheduled_history_errors_are_redacted_only_in_the_public_projection() -> None:
    from gateway.SchedulerRouter import createSchedulerRouter
    raw = 'Synthetic task failure api_key=synthetic-secret'
    record = {'error': raw, 'error_ui': {'code':'errors.requestFailed','message':raw,'detail':raw}}
    manager = SimpleNamespace(getTask=lambda task_id: object(), listRuns=lambda task_id: [record])
    app = FastAPI()
    app.include_router(createSchedulerRouter(manager))
    with TestClient(app) as client:
        response = client.get('/tasks/synthetic/runs')
        assert response.status_code == 200
        assert 'synthetic-secret' not in response.text
        assert response.json()[0]['error'] == 'Synthetic task failure api_key=[redacted]'
    assert record['error'] == raw and record['error_ui']['message'] == raw
