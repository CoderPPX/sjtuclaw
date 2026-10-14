"""Production bootstrap must not import retired runtime/provider/tool bridges."""

from __future__ import annotations

import subprocess
import sys
import unittest


class ProductionWiringTest(unittest.TestCase):
    def test_runtime_import_is_pydantic_only(self) -> None:
        script = """
import sys
import app.runtime
legacy = {
    'agent.runtime.AgentRuntime',
    'agent.runtime.ChatResponse',
    'agent.providers.LLMClient',
    'agent.providers.ProviderAdapter',
    'agent.providers.OpenAIAdapter',
    'agent.providers.AnthropicAdapter',
    'agent.tools.Tool',
    'agent.tools.ToolDefinition',
    'agent.tools.ToolCall',
    'agent.tools.ToolResult',
    'agent.tools.ToolRegistry',
    'agent.tools.ToolExecutor',
    'agent.tools.WorkspaceTools',
    'agent.integrations.mcp.MCPClient',
    'agent.integrations.mcp.MCPToolAdapter',
}
print(sorted(legacy.intersection(sys.modules)))
"""
        completed = subprocess.run(
            [sys.executable, "-c", script],
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.stdout.strip(), "[]")



class NativeBootstrapTest(unittest.TestCase):
    def test_full_bootstrap_serves_pc_app_and_native_conversation(self):
        from pathlib import Path
        script = r'''
import json,os,sys,tempfile,shutil
from pathlib import Path
from fastapi.testclient import TestClient
from pydantic_ai.models.test import TestModel
root=Path(sys.argv[1])
with tempfile.TemporaryDirectory() as directory:
    workspace=Path(directory);(workspace/'config').mkdir()
    shutil.copytree(root/'skills',workspace/'skills')
    shutil.copyfile(root/'config/runtime.example.json',workspace/'config/runtime.json')
    shutil.copyfile(root/'config/documents.example.json',workspace/'config/documents.json')
    shutil.copyfile(root/'config/soul.example.md',workspace/'config/soul.md')
    config={'version':3,'default':{'provider_id':'test','model_name':'test'},'providers':{'test':{'name':'Test','protocol':'openai_chat','base_url':'https://provider.invalid/v1','api_key':'test','models':{'test':{'max_tokens':8192}}}}}
    (workspace/'config/models.json').write_text(json.dumps(config))
    os.chdir(workspace)
    from app.runtime import buildRuntime,getPydanticRunner,getSessionService
    from app.webserver.Server import createWebServerApp
    buildRuntime()
    getPydanticRunner()._model_resolver=lambda owner:TestModel(call_tools=[],custom_output_text='native reply')
    with TestClient(createWebServerApp(getSessionService())) as client:
        assert client.get('/').status_code==200
        assert client.get('/static/app.js').status_code==200
        owner=client.post('/chats',json={'title':'Bootstrap'}).json()['chat_id']
        assert client.post('/chat',json={'chat_id':owner,'message':'hello'}).json()['assistant_message']=='native reply'
        assert client.get('/chats/'+owner).json()['messages'][-1]['content']=='native reply'
        assert not any(name in sys.modules for name in ('agent.runtime.Messages','agent.runtime.AgentRuntime','agent.chats.ChatManager','agent.approval.ApprovalManager'))
print('bootstrap passed')
'''
        completed = subprocess.run([sys.executable,'-c',script,str(Path(__file__).resolve().parent.parent)],
                                   text=True,capture_output=True,timeout=30)
        self.assertEqual(completed.returncode,0,completed.stdout+completed.stderr)
        self.assertIn('bootstrap passed',completed.stdout)

if __name__ == "__main__":
    unittest.main(verbosity=2)
