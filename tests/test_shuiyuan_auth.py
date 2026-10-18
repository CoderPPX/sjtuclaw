"""Synthetic authorization only: no real configuration, browser or forum calls."""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
import importlib
import json
from pathlib import Path
import threading
from unittest import mock

from cryptography.hazmat.primitives.asymmetric import padding
from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest

from agent.integrations.shuiyuan.ShuiyuanAuth import ShuiyuanAuth, ShuiyuanAuthError
from agent.integrations.shuiyuan.ShuiyuanClient import ShuiyuanClient
from agent.integrations.shuiyuan.ShuiyuanConfig import ShuiyuanConfig, loadShuiyuanConfig, saveShuiyuanConfig
from gateway.AuthRouter import AuthRouter


@pytest.fixture
def config_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "config" / "shuiyuan.json"
    module = importlib.import_module("agent.integrations.shuiyuan.ShuiyuanConfig")
    monkeypatch.setattr(module, "SHUIYUAN_CONFIG_PATH", path)
    return path


@pytest.fixture
def forum(monkeypatch: pytest.MonkeyPatch) -> dict:
    state = {"status": 200, "body": {"current_user": {"username": "synthetic"}}, "calls": []}

    def get(url: str, **kwargs: object) -> httpx.Response:
        state["calls"].append((url, kwargs))
        return httpx.Response(state["status"], json=state["body"], request=httpx.Request("GET", url))

    monkeypatch.setattr("agent.integrations.shuiyuan.ShuiyuanClient.httpx.get", get)
    return state


def response(auth: ShuiyuanAuth, request_id: str, key: object = "synthetic-new-key", nonce: str | None = None) -> str:
    request = auth._pending[request_id].request
    data = json.dumps({"key": key, "nonce": request.nonce if nonce is None else nonce}).encode()
    return base64.b64encode(request.private_key.public_key().encrypt(data, padding.PKCS1v15())).decode()


def test_http_authorization_roundtrip_single_use_and_no_secrets(config_path: Path, forum: dict) -> None:
    saveShuiyuanConfig(ShuiyuanConfig(site_url="https://forum.example", avatar_size=320))
    reloaded = []
    router = AuthRouter(shuiyuan_reloader=lambda: reloaded.append(loadShuiyuanConfig().api_key))
    app = FastAPI()
    app.include_router(router.createRouter())
    with TestClient(app) as client:
        assert client.get("/auth/sjtu/status").json()["shuiyuan"] == {"configured": False}
        started = client.post("/auth/sjtu/shuiyuan/begin").json()
        assert set(started) == {"site", "request_id", "auth_url", "expires_in"}
        assert "scopes=read%2Cwrite" in started["auth_url"]
        assert "private_key" not in started
        encrypted = response(router._shuiyuan_auth, started["request_id"])
        body = {"request_id": started["request_id"], "encrypted_payload": encrypted}
        result = client.post("/auth/sjtu/shuiyuan/complete", json=body)
        assert result.json() == {"saved": True, "valid": True}
        assert "synthetic-new-key" not in result.text
        assert reloaded == ["synthetic-new-key"]
        assert client.post("/auth/sjtu/shuiyuan/complete", json=body).status_code == 410
        assert client.get("/auth/sjtu/status").json()["shuiyuan"] == {"configured": True, "valid": True}
    saved = loadShuiyuanConfig()
    assert saved.avatar_size == 320
    assert saved.client_id
    assert forum["calls"][0][1]["headers"] == {"User-Api-Key": "synthetic-new-key", "User-Api-Client-Id": saved.client_id}
    assert config_path.is_file()


def test_failed_response_preserves_previous_and_can_retry(config_path: Path, forum: dict) -> None:
    saveShuiyuanConfig(ShuiyuanConfig(api_key="previous", api_username="not-a-client-id"))
    auth = ShuiyuanAuth()
    rid = auth.begin()["request_id"]
    for payload in ("invalid", response(auth, rid, nonce="wrong"), response(auth, rid, key=[])):
        with pytest.raises(ShuiyuanAuthError):
            auth.complete(rid, payload)
        assert loadShuiyuanConfig().api_key == "previous"
    forum["status"] = 401
    with pytest.raises(ShuiyuanAuthError, match="Authorization is invalid"):
        auth.complete(rid, response(auth, rid))
    assert loadShuiyuanConfig().api_key == "previous"
    forum["status"] = 200
    forum["body"] = {"current_user": {"username": None}}
    with pytest.raises(ShuiyuanAuthError, match="signed-in account"):
        auth.complete(rid, response(auth, rid))
    forum["body"] = {"current_user": {"username": "synthetic"}}
    auth.complete(rid, response(auth, rid))
    assert "User-Api-Client" not in forum["calls"][-1][1]["headers"]


def test_cancel_expiry_and_parallel_requests(config_path: Path, forum: dict) -> None:
    auth = ShuiyuanAuth()
    first, second = auth.begin()["request_id"], auth.begin()["request_id"]
    payload = response(auth, first)
    auth.cancel(first)
    with pytest.raises(ShuiyuanAuthError) as exc:
        auth.complete(first, payload)
    assert exc.value.status_code == 410
    auth._pending[second].expires_at = 0
    with pytest.raises(ShuiyuanAuthError):
        auth.complete(second, "valid-looking")
    assert not config_path.exists()


def test_cancel_and_duplicate_during_verification(config_path: Path, forum: dict) -> None:
    auth = ShuiyuanAuth()
    rid = auth.begin()["request_id"]
    payload = response(auth, rid)
    started, release = threading.Event(), threading.Event()

    def verify(_config: ShuiyuanConfig) -> None:
        started.set()
        assert release.wait(5)

    with mock.patch.object(auth, "_verify", side_effect=verify), ThreadPoolExecutor() as pool:
        future = pool.submit(auth.complete, rid, payload)
        assert started.wait(5)
        with pytest.raises(ShuiyuanAuthError) as exc:
            auth.complete(rid, payload)
        assert exc.value.status_code == 409
        auth.cancel(rid)
        release.set()
        with pytest.raises(ShuiyuanAuthError):
            future.result(5)
    assert not config_path.exists()


def test_recheck_is_fresh_and_transient_failures_preserve_status(config_path: Path, forum: dict) -> None:
    saveShuiyuanConfig(ShuiyuanConfig(api_key="previous"))
    auth = ShuiyuanAuth()
    assert auth.status() == {"configured": True}
    assert auth.status(True)["valid"] is True
    for status in (429, 503, 403):
        forum["status"] = status
        result = auth.status(True)
        assert result["valid"] is True and result["error"]
    forum["status"] = 401
    assert auth.status(True) == {"configured": True, "valid": False}
    assert len(forum["calls"]) == 5
    assert loadShuiyuanConfig().api_key == "previous"
    saveShuiyuanConfig(ShuiyuanConfig(api_key="different-key"))
    assert auth.status() == {"configured": True}


def test_reload_failure_rolls_back_and_can_retry(config_path: Path, forum: dict) -> None:
    saveShuiyuanConfig(ShuiyuanConfig(api_key="previous", avatar_size=320))
    reloader = mock.Mock(side_effect=RuntimeError("synthetic failure"))
    auth = ShuiyuanAuth(reloader)
    rid = auth.begin()["request_id"]
    payload = response(auth, rid)
    with pytest.raises(ShuiyuanAuthError, match="activate"):
        auth.complete(rid, payload)
    assert loadShuiyuanConfig().api_key == "previous"
    reloader.side_effect = None
    auth.complete(rid, payload)
    assert loadShuiyuanConfig().api_key == "synthetic-new-key"


def test_header_and_anonymous_result(config_path: Path, forum: dict) -> None:
    forum["body"] = {"current_user": None}
    client = ShuiyuanClient(ShuiyuanConfig(api_key="key", client_id="client", api_username="someone"))
    assert client.getCurrentUsername() == ""
    assert forum["calls"][0][1]["headers"] == {"User-Api-Key": "key", "User-Api-Client-Id": "client"}


def test_hot_reload_first_configuration_and_workflow_snapshot(config_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.runtime as runtime
    from agent.integrations.IntegrationRegistry import IntegrationManifest, IntegrationRegistry
    from agent.runtime.ConversationRunner import PydanticConversationRunner
    from agent.workflows.WorkflowRegistry import WorkflowRegistry
    registry = WorkflowRegistry()
    integrations = IntegrationRegistry()
    integrations.register(IntegrationManifest("shuiyuan"))
    runner = object.__new__(PydanticConversationRunner)
    runner._integration_lock = threading.RLock()
    runner._workflow_registry = registry
    runner._shuiyuan_client = None
    monkeypatch.setattr(runtime, "_pydantic_runner", runner)
    monkeypatch.setattr(runtime, "_workflow_registry", registry)
    monkeypatch.setattr(runtime, "_integration_registry", integrations)
    monkeypatch.setattr(runtime, "_auxiliary_client", object())
    monkeypatch.setattr(runtime, "_shuiyuan_client", None)
    monkeypatch.setattr(runtime, "loadWorkflowConfig", lambda: {})
    saveShuiyuanConfig(ShuiyuanConfig(api_key="first"))
    runtime.reloadShuiyuan()
    first_client = runner._shuiyuan_client
    first_workflows = registry.snapshot()
    first_spec = first_workflows.get("shuiyuan_deepsearch")
    assert first_spec.run.__self__._client is first_client
    assert "shuiyuan" in integrations.activeNames()
    saveShuiyuanConfig(ShuiyuanConfig(api_key="second"))
    runtime.reloadShuiyuan()
    assert runner._shuiyuan_client is not first_client
    assert first_client._config.api_key == "first"
    assert first_workflows.get("shuiyuan_deepsearch") is first_spec
    assert registry.get("shuiyuan_deepsearch").run.__self__._client is runner._shuiyuan_client


def test_pending_expiry_discards_private_request(config_path: Path) -> None:
    auth = ShuiyuanAuth()
    rid = auth.begin()["request_id"]
    timer = auth._pending[rid].expiry_timer
    assert timer is not None and timer.daemon
    # Run the expiry callback directly instead of waiting ten minutes.
    timer.function(*timer.args, **timer.kwargs)
    assert rid not in auth._pending
    assert timer.finished.is_set()


def test_standalone_uses_shared_service_without_optimistic_success(config_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from PyQt6.QtWidgets import QApplication
    from app.shuiyuan.ApiKeyDialog import ApiKeyDialog
    app = QApplication.instance() or QApplication([])
    assert app is not None
    dialog = ApiKeyDialog()
    work = mock.Mock()
    monkeypatch.setattr(dialog, "_work", work)
    dialog._onGetKey()
    assert work.call_args.args[0] == "begin"
    assert work.call_args.args[1].__self__ is dialog._auth
    with mock.patch("app.shuiyuan.ApiKeyDialog.QDesktopServices.openUrl", return_value=True) as opener:
        dialog._completed("begin", {"request_id": "synthetic", "auth_url": "https://forum.example/auth"}, "")
        opener.assert_called_once()
    dialog._paste_edit.setPlainText("encrypted")
    dialog._onDecrypt()
    assert work.call_args.args[0] == "complete"
    assert "Signed in" not in dialog._status.text()
    dialog._completed("complete", None, "Synthetic failure")
    assert dialog._request is not None
    assert dialog._paste_edit.toPlainText() == "encrypted"
    dialog._completed("complete", {"saved": True}, "")
    assert dialog._request is None
    assert dialog._paste_edit.toPlainText() == ""
    dialog.reject()
