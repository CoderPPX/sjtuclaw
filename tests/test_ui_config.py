"""Tests for per-entry UI theme config.

Covers ``config/webgui.json`` / ``config/webserver.json`` loading
(``app.webgui.UiConfig``) and the WebServer's injection of the config into
``index.html`` as ``window.__UI_CONFIG__`` (``app.webserver.Server``).
"""

import json

import pytest

from app.webgui import UiConfig
from app.webgui.UiConfig import UiConfigConflict, UiConfigError, loadUiConfig


def test_default_when_file_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    cfg = loadUiConfig("webgui")
    assert cfg.default_theme == "dark"
    assert len(cfg.themes) == 2
    assert {t.id for t in cfg.themes} == {"light", "dark"}
    assert cfg.default_accent == "green"
    assert cfg.revision == 0
    assert {a.id for a in cfg.accents} == {"green", "blue", "purple", "orange", "yellow", "rose"}


def test_webgui_example_defaults_light(tmp_path, monkeypatch):
    # User preference files are mutable and ignored; validate the committed
    # product default from the example template instead.
    source = UiConfig.CONFIG_DIR / "webgui.example.json"
    (tmp_path / source.name).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    cfg = loadUiConfig("webgui")
    assert cfg.default_theme == "light"
    assert any(t.id == "light" and t.tone == "light" for t in cfg.themes)
    assert cfg.default_accent == "green"


def test_webserver_example_defaults_dark(tmp_path, monkeypatch):
    source = UiConfig.CONFIG_DIR / "webserver.example.json"
    (tmp_path / source.name).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    cfg = loadUiConfig("webserver")
    assert cfg.default_theme == "dark"
    assert cfg.default_accent == "green"


def test_custom_config(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.json").write_text(json.dumps({
        "default_theme": "frost",
        "themes": [
            {"id": "frost", "name": "Frost", "tone": "light", "desc": "x", "swatches": ["#a", "#b"]},
            {"id": "nocturne", "name": "Nocturne", "tone": "dark", "desc": "y", "swatches": ["#c"]},
        ],
    }), encoding="utf-8")
    cfg = loadUiConfig("webgui")
    assert cfg.default_theme == "frost"
    assert len(cfg.themes) == 2
    assert cfg.themes[0].swatches == ["#a", "#b"]


def test_malformed_json_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.json").write_text("{not json", encoding="utf-8")
    cfg = loadUiConfig("webgui")
    assert cfg.default_theme == "dark"
    assert cfg.default_accent == "green"


def test_missing_fields_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.json").write_text(
        json.dumps({"default_theme": "linen"}), encoding="utf-8",
    )
    cfg = loadUiConfig("webgui")
    assert cfg.default_theme == "dark"
    assert cfg.default_accent == "green"


def test_invalid_default_theme_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.json").write_text(json.dumps({
        "default_theme": "linen",
        "themes": [{"id": "nocturne", "name": "N", "tone": "dark", "desc": "", "swatches": []}],
    }), encoding="utf-8")
    cfg = loadUiConfig("webgui")
    assert cfg.default_theme == "dark"
    assert {theme.id for theme in cfg.themes} == {"light", "dark"}


def test_invalid_default_accent_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.json").write_text(json.dumps({
        "default_theme": "light",
        "default_accent": "amber",
        "themes": [{"id": "light", "name": "L", "tone": "light", "desc": "", "swatches": []}],
        "accents": [{"id": "green", "name": "G", "color": "#0a7", "desc": ""}],
    }), encoding="utf-8")
    cfg = loadUiConfig("webgui")
    assert cfg.default_accent == "green"


def test_save_ui_preferences_creates_and_updates_config(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.example.json").write_text(json.dumps({
        "default_theme": "dark",
        "default_accent": "green",
        "themes": [
            {"id": "light", "name": "Light", "tone": "light", "desc": "", "swatches": []},
            {"id": "dark", "name": "Dark", "tone": "dark", "desc": "", "swatches": []},
        ],
        "accents": [{"id": "green", "name": "Green", "color": "#0a7", "desc": ""},
                    {"id": "orange", "name": "Orange", "color": "#f90", "desc": ""}],
    }), encoding="utf-8")
    cfg = UiConfig.saveUiPreferences("webgui", default_theme="light", default_accent="orange")
    assert cfg.default_theme == "light"
    assert cfg.default_accent == "orange"
    persisted = json.loads((tmp_path / "webgui.json").read_text(encoding="utf-8"))
    assert persisted["default_theme"] == "light"
    assert persisted["default_accent"] == "orange"
    assert persisted["revision"] == 1


def test_save_ui_preferences_rejects_stale_revision(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    first = UiConfig.saveUiPreferences("webgui", default_theme="light", expected_revision=0)
    assert first.revision == 1
    with pytest.raises(UiConfigConflict):
        UiConfig.saveUiPreferences("webgui", default_accent="orange", expected_revision=0)


def test_unknown_entry_raises():
    with pytest.raises(UiConfigError):
        loadUiConfig("mobile")


def test_falls_back_to_example_json(tmp_path, monkeypatch):
    # No webgui.json, only the committed webgui.example.json -> loads it.
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.example.json").write_text(json.dumps({
        "default_theme": "frost",
        "themes": [{"id": "frost", "name": "Frost", "tone": "light", "desc": "", "swatches": ["#a"]}],
    }), encoding="utf-8")
    cfg = loadUiConfig("webgui")
    assert cfg.default_theme == "frost"


def test_json_overrides_example(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.example.json").write_text(json.dumps({
        "default_theme": "frost",
        "themes": [{"id": "frost", "name": "F", "tone": "light", "desc": "", "swatches": []}],
    }), encoding="utf-8")
    (tmp_path / "webgui.json").write_text(json.dumps({
        "default_theme": "linen",
        "themes": [{"id": "linen", "name": "L", "tone": "light", "desc": "", "swatches": []}],
    }), encoding="utf-8")
    cfg = loadUiConfig("webgui")
    assert cfg.default_theme == "linen"


def test_renderIndex_injects_per_entry_config(tmp_path, monkeypatch):
    from app.webserver import Server
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.json").write_text(json.dumps({
        "default_theme": "linen",
        "themes": [{"id": "linen", "name": "Linen", "tone": "light", "desc": "", "swatches": ["#x"]}],
    }), encoding="utf-8")
    (tmp_path / "webserver.json").write_text(json.dumps({
        "default_theme": "nocturne",
        "themes": [{"id": "nocturne", "name": "Nocturne", "tone": "dark", "desc": "", "swatches": ["#y"]}],
    }), encoding="utf-8")

    gui_html = Server._renderIndex("webgui")
    assert "window.__UI_CONFIG__" in gui_html
    assert '"default_theme": "linen"' in gui_html
    assert '/static/chatgpt.css?v=' in gui_html
    # katex.css is lazy-loaded by lib/markdown.js, not statically linked.
    assert '/static/katex.css?v=' not in gui_html

    ws_html = Server._renderIndex("webserver")
    assert '"default_theme": "nocturne"' in ws_html


def test_renderIndex_uses_fallback_on_config_error(tmp_path, monkeypatch):
    from app.webserver import Server
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.json").write_text("{broken", encoding="utf-8")
    html = Server._renderIndex("webgui")
    assert 'window.__UI_CONFIG__={"default_theme": "dark"' in html
    assert 'window.__UI_ENTRY__="webgui"' in html


def test_locale_defaults_to_the_base_language(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    assert loadUiConfig("webgui").default_locale == "en"


def test_locale_roundtrips_and_rejects_unknown_values(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    cfg = UiConfig.saveUiPreferences("webgui", default_locale="zh_TW")
    assert cfg.default_locale == "zh_TW"
    assert json.loads((tmp_path / "webgui.json").read_text(encoding="utf-8"))[
        "default_locale"] == "zh_TW"
    assert loadUiConfig("webgui").default_locale == "zh_TW"
    with pytest.raises(UiConfigError):
        UiConfig.saveUiPreferences("webgui", default_locale="de")


def test_bcp47_preference_is_folded_onto_a_catalog(tmp_path, monkeypatch):
    # Hand-edited configs are normal here, so a browser-style tag loads rather
    # than silently dropping the language choice.
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.json").write_text(json.dumps({
        "default_theme": "dark",
        "themes": [{"id": "dark", "name": "Dark", "tone": "dark", "desc": "", "swatches": []}],
        "default_locale": "zh-Hant",
    }), encoding="utf-8")
    assert loadUiConfig("webgui").default_locale == "zh_TW"


def test_renderIndex_injects_the_locale(tmp_path, monkeypatch):
    from app.webserver import Server
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.json").write_text(json.dumps({
        "default_theme": "dark",
        "themes": [{"id": "dark", "name": "Dark", "tone": "dark", "desc": "", "swatches": []}],
        "default_locale": "zh_CN",
    }), encoding="utf-8")
    assert '"default_locale": "zh_CN"' in Server._renderIndex("webgui")


def test_locale_change_notifies_only_the_desktop_shell(tmp_path, monkeypatch):
    """A web page reloads itself; the Qt shell has to be told to rebuild menus."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app import runtime
    from gateway.ConfigRouter import ConfigRouter

    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    notices: list[str] = []
    monkeypatch.setattr(runtime, "_locale_listener", lambda: notices.append("notified"))
    app = FastAPI()
    app.include_router(ConfigRouter().createRouter())
    client = TestClient(app)

    for entry in ("webserver", "webgui"):
        response = client.put("/config/ui", json={"entry": entry, "default_locale": "zh_TW"})
        assert response.status_code == 200, response.text
    assert notices == ["notified"]


def test_listener_failure_does_not_fail_the_save(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app import runtime
    from gateway.ConfigRouter import ConfigRouter

    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)

    def explode() -> None:
        raise RuntimeError("tray is gone")

    monkeypatch.setattr(runtime, "_locale_listener", explode)
    app = FastAPI()
    app.include_router(ConfigRouter().createRouter())
    client = TestClient(app)
    response = client.put("/config/ui", json={"entry": "webgui", "default_locale": "en"})
    assert response.status_code == 200
    assert loadUiConfig("webgui").default_locale == "en"
