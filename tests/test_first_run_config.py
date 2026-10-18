"""First-run configuration uses versioned defaults, never private user files."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import importlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from app.runtime.BootstrapConfig import ensureDefaultConfigs
from agent.providers.ModelCatalog import ModelCatalog, ModelCatalogError
from agent.integrations.shuiyuan.ShuiyuanConfig import ShuiyuanConfigError, loadShuiyuanConfig


def test_creates_only_runtime_and_soul_and_preserves_existing_files(tmp_path: Path) -> None:
    config = tmp_path/'config'
    ensureDefaultConfigs(config)
    root = Path(__file__).resolve().parent.parent
    assert (config/'runtime.json').read_bytes() == (root/'config/runtime.example.json').read_bytes()
    assert (config/'soul.md').read_bytes() == (root/'config/soul.example.md').read_bytes()
    assert {p.name for p in config.iterdir() if p.suffix != '.lock'} == {'runtime.json','soul.md'}
    (config/'soul.md').write_text('custom personality',encoding='utf-8')
    (config/'runtime.json').write_text('{invalid existing config',encoding='utf-8')
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _:ensureDefaultConfigs(config), range(8)))
    assert (config/'soul.md').read_text() == 'custom personality'
    assert (config/'runtime.json').read_text() == '{invalid existing config'


def test_concurrent_first_run_and_broken_symlink_are_not_overwritten(tmp_path: Path) -> None:
    config=tmp_path/'config'
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _:ensureDefaultConfigs(config),range(8)))
    assert json.loads((config/'runtime.json').read_text())['shell'] is None
    (config/'soul.md').unlink()
    try:
        (config/'soul.md').symlink_to(tmp_path/'missing-user-file')
    except (OSError,NotImplementedError):
        pytest.skip('Symlinks unavailable')
    ensureDefaultConfigs(config)
    assert (config/'soul.md').is_symlink()
    assert not (tmp_path/'missing-user-file').exists()


def test_missing_models_stay_in_memory_and_invalid_files_raise(tmp_path: Path) -> None:
    path=tmp_path/'models.json'
    catalog=ModelCatalog(path)
    assert catalog.defaultSelection is None
    assert catalog.configDict() == {'version':3,'default':None,'providers':{}}
    assert catalog.catalogDict()['providers'] == {}
    assert not path.exists()
    with pytest.raises(ModelCatalogError, match='Configure a model'):
        catalog.resolve()
    for text in ('{broken','[]','{"version":3,"providers":{"broken":{}}}', '{"version":3,"providers":{},"default":{"provider_id":"x","model_name":"y"}}'):
        path.write_text(text,encoding='utf-8')
        with pytest.raises(ModelCatalogError):
            ModelCatalog(path)
        assert path.read_text() == text


@pytest.mark.parametrize('value',['{broken','[]','null','{"api_key":null}','{"site_url":12}','{"avatar_size":true}','{"avatar_size":0}','{"avatar_size":"bad"}'])
def test_invalid_shuiyuan_is_reported_without_changing_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    module=importlib.import_module('agent.integrations.shuiyuan.ShuiyuanConfig')
    path=tmp_path/'shuiyuan.json'
    monkeypatch.setattr(module,'SHUIYUAN_CONFIG_PATH',path)
    assert not loadShuiyuanConfig().hasApiKey
    path.write_text(value,encoding='utf-8')
    with pytest.raises(ShuiyuanConfigError):
        loadShuiyuanConfig()
    assert path.read_text() == value


def test_full_runtime_without_any_local_config_then_save_first_model(tmp_path: Path) -> None:
    root=Path(__file__).resolve().parent.parent
    script=r'''
import json,os,sys
from pathlib import Path
import httpx
from fastapi.testclient import TestClient
from pydantic_ai.models.test import TestModel
os.chdir(sys.argv[1])
# Accidental provider/auth probes fail immediately; TestClient uses ASGI.
def blocked(*args,**kwargs):raise AssertionError('Unexpected outbound HTTP request')
httpx.HTTPTransport.handle_request=blocked
httpx.AsyncHTTPTransport.handle_async_request=blocked
from app.runtime import buildRuntime,getSessionService,getModelCatalog,getPydanticRunner,getModelName
from app.webserver.Server import createWebServerApp
buildRuntime()
assert Path('config/runtime.json').is_file()
assert Path('config/soul.md').is_file()
assert not Path('config/models.json').exists()
assert not getModelName()
assert getModelCatalog().defaultSelection is None
# ASGI TestClient uses its own in-process transport.
with TestClient(createWebServerApp(getSessionService()),base_url='http://localhost') as client:
    assert client.get('/').status_code==200
    assert client.get('/static/app.js').status_code==200
    empty=client.get('/config/models').json()
    assert empty=={'version':3,'default':None,'providers':{}}
    assert client.get('/models/catalog').json()['default'] is None
    assert client.get('/auth/sjtu/status').status_code==200
    assert client.get('/config/runtime').status_code==200
    assert not Path('config/models.json').exists()
    created=client.post('/chats',json={'title':'No model yet'})
    assert created.status_code==200,created.text
    owner=created.json()['chat_id']
    assert not created.json()['model_available']
    assert created.json()['model_selection'] is None
    failed=client.post('/chat',json={'chat_id':owner,'message':'no model configured'})
    assert 'Configure a model' in failed.json()['error'],failed.text
    config={'version':3,'default':{'provider_id':'synthetic','model_name':'synthetic-model'},'providers':{'synthetic':{'name':'Synthetic','protocol':'openai_chat','base_url':'https://provider.invalid/v1','api_key':'synthetic','models':{'synthetic-model':{'max_tokens':50000,'context_size':1000000,'compaction_threshold':900000}}}}}
    response=client.put('/config/models',json=config)
    assert response.status_code==200,response.text
    assert Path('config/models.json').is_file()
    assert getModelName()=='synthetic:synthetic-model'
    assert client.get('/chats/'+owner).json()['model_available']
    getPydanticRunner()._model_resolver=lambda record:TestModel(call_tools=[],custom_output_text='first model active')
    answer=client.post('/chat',json={'chat_id':owner,'message':'synthetic request'})
    assert answer.json()['assistant_message']=='first model active',answer.text
    assert client.get('/chats/'+owner).json()['messages'][-1]['content']=='first model active'
for name in ('permissions','desktop','webgui','webserver','mcp','comfyui','shuiyuan','sjtu','canvas','search'):
    assert not Path('config/'+name+'.json').exists(),name
print('first-run passed')
'''
    completed=subprocess.run([sys.executable,'-c',script,str(tmp_path)],cwd=root,text=True,capture_output=True,timeout=30)
    assert completed.returncode==0,completed.stdout+completed.stderr
    assert 'first-run passed' in completed.stdout
