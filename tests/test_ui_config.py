"""Tests for per-entry UI theme config.

Covers ``config/webgui.json`` / ``config/webserver.json`` loading
(``app.webgui.UiConfig``) and the WebServer's injection of the config into
``index.html`` as ``window.__UI_CONFIG__`` (``app.webserver.server``).
"""

import json

import pytest

from app.webgui import UiConfig
from app.webgui.UiConfig import UiConfigError, loadUiConfig


def test_default_when_file_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    cfg = loadUiConfig("webgui")
    assert cfg.default_theme == "nocturne"
    assert len(cfg.themes) == 6
    assert {t.id for t in cfg.themes} == {
        "linen", "gallery", "frost", "nocturne", "aubergine", "graphite",
    }


def test_real_webgui_config_defaults_light():
    # The committed config/webgui.json is the desktop entry -> light default.
    cfg = loadUiConfig("webgui")
    assert cfg.default_theme == "linen"
    assert any(t.id == "linen" and t.tone == "light" for t in cfg.themes)


def test_real_webserver_config_defaults_dark():
    cfg = loadUiConfig("webserver")
    assert cfg.default_theme == "nocturne"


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


def test_malformed_json_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(UiConfigError):
        loadUiConfig("webgui")


def test_missing_fields_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.json").write_text(
        json.dumps({"default_theme": "linen"}), encoding="utf-8",
    )
    with pytest.raises(UiConfigError):
        loadUiConfig("webgui")


def test_default_not_in_themes_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.json").write_text(json.dumps({
        "default_theme": "linen",
        "themes": [{"id": "nocturne", "name": "N", "tone": "dark", "desc": "", "swatches": []}],
    }), encoding="utf-8")
    with pytest.raises(UiConfigError):
        loadUiConfig("webgui")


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
    from app.webserver import server
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.json").write_text(json.dumps({
        "default_theme": "linen",
        "themes": [{"id": "linen", "name": "Linen", "tone": "light", "desc": "", "swatches": ["#x"]}],
    }), encoding="utf-8")
    (tmp_path / "webserver.json").write_text(json.dumps({
        "default_theme": "nocturne",
        "themes": [{"id": "nocturne", "name": "Nocturne", "tone": "dark", "desc": "", "swatches": ["#y"]}],
    }), encoding="utf-8")

    gui_html = server._renderIndex("webgui")
    assert "window.__UI_CONFIG__" in gui_html
    assert '"default_theme": "linen"' in gui_html

    ws_html = server._renderIndex("webserver")
    assert '"default_theme": "nocturne"' in ws_html


def test_renderIndex_null_on_config_error(tmp_path, monkeypatch):
    from app.webserver import server
    monkeypatch.setattr(UiConfig, "CONFIG_DIR", tmp_path)
    (tmp_path / "webgui.json").write_text("{broken", encoding="utf-8")
    html = server._renderIndex("webgui")
    assert "window.__UI_CONFIG__=null" in html
