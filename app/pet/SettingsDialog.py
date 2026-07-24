"""Settings dialog: model switch, approval mode, pet options.

Model switching reuses config/models.json + app.runtime.reloadModels() (same
logic as the web ConfigRouter, in-process). Approval mode and pet options are
stored in data/pet_settings.json (the pet's own prefs; the pet runs unattended
so default is 'full').
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QSlider, QTabWidget, QVBoxLayout, QWidget,
)

from agent.approval.ApprovalManager import ApprovalManager
from app.pet.PetConfig import PetSettings, loadPetSettings, savePetSettings

_MODELS_PATH = Path("config/models.json")


def _readModels() -> dict:
    return json.loads(_MODELS_PATH.read_text(encoding="utf-8"))


def _writeModels(data: dict) -> None:
    _MODELS_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


class SettingsDialog(QDialog):
    def __init__(
        self,
        approval_manager: ApprovalManager,
        reload_models: Callable[[], None],
        on_pet_applied: Callable[[PetSettings], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("桌宠设置")
        self.resize(440, 380)
        self._am = approval_manager
        self._reload_models = reload_models
        self._on_pet_applied = on_pet_applied

        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)

        # ── Model ──
        model_tab = QWidget()
        mlayout = QVBoxLayout(model_tab)
        mlayout.addWidget(QLabel("默认模型："))
        self._model_combo = QComboBox()
        mlayout.addWidget(self._model_combo)
        mlayout.addWidget(QLabel("切换后下次对话生效（reloadModels）。"))
        mlayout.addStretch(1)
        tabs.addTab(model_tab, "模型")

        # ── Approval ──
        appr_tab = QWidget()
        alayout = QVBoxLayout(appr_tab)
        alayout.addWidget(QLabel("审批模式（本宠物进程）："))
        self._mode_combo = QComboBox()
        self._mode_combo.addItems(["full", "accept_edits", "ask", "plan"])
        alayout.addWidget(self._mode_combo)
        alayout.addWidget(QLabel(
            "full=全部自动（推荐，宠物无审批UI）  accept_edits=自动批准写操作\n"
            "ask=每次询问（会阻塞，无UI处理）  plan=只读"))
        alayout.addStretch(1)
        tabs.addTab(appr_tab, "审批")

        # ── Pet ──
        pet_tab = QWidget()
        playout = QVBoxLayout(pet_tab)
        playout.addWidget(QLabel("GIF 路径（留空用内置角色）："))
        self._gif_edit = QLineEdit()
        gif_btn = QPushButton("浏览…")
        row = QHBoxLayout()
        row.addWidget(self._gif_edit)
        row.addWidget(gif_btn)
        playout.addLayout(row)
        self._on_top_chk = QCheckBox("窗口置顶")
        self._tray_chk = QCheckBox("启动时收入托盘")
        playout.addWidget(self._on_top_chk)
        playout.addWidget(self._tray_chk)
        playout.addWidget(QLabel("动画速度"))
        self._speed_slider = QSlider(Qt.Orientation.Horizontal)
        self._speed_slider.setRange(5, 20)
        self._speed_slider.setValue(10)
        playout.addWidget(self._speed_slider)
        playout.addStretch(1)
        tabs.addTab(pet_tab, "宠物")

        # ── Buttons ──
        btns = QHBoxLayout()
        apply_btn = QPushButton("应用")
        ok_btn = QPushButton("确定")
        cancel_btn = QPushButton("取消")
        btns.addStretch(1)
        btns.addWidget(apply_btn)
        btns.addWidget(ok_btn)
        btns.addWidget(cancel_btn)
        layout.addLayout(btns)

        ok_btn.clicked.connect(self._applyAndClose)
        apply_btn.clicked.connect(self._apply)
        cancel_btn.clicked.connect(self.reject)
        gif_btn.clicked.connect(self._browseGif)

        self._load()

    def _load(self) -> None:
        try:
            models = _readModels()
            self._model_combo.addItems(list(models.get("models", {}).keys()))
            self._model_combo.setCurrentText(models.get("default", ""))
        except Exception:
            pass
        try:
            self._mode_combo.setCurrentText(self._am.permission_mode())
        except Exception:
            self._mode_combo.setCurrentText("full")
        s = loadPetSettings()
        self._gif_edit.setText(s.gif_path)
        self._on_top_chk.setChecked(s.always_on_top)
        self._tray_chk.setChecked(s.start_in_tray)
        self._speed_slider.setValue(int(s.animation_speed * 10))

    def _browseGif(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择 GIF", "", "GIF (*.gif)")
        if path:
            self._gif_edit.setText(path)

    def _collectPet(self) -> PetSettings:
        return PetSettings(
            gif_path=self._gif_edit.text().strip(),
            always_on_top=self._on_top_chk.isChecked(),
            start_in_tray=self._tray_chk.isChecked(),
            animation_speed=self._speed_slider.value() / 10.0,
            approval_mode=self._mode_combo.currentText(),
        )

    def _apply(self) -> None:
        # Model
        try:
            models = _readModels()
            new_default = self._model_combo.currentText()
            if new_default and models.get("default") != new_default:
                models["default"] = new_default
                _writeModels(models)
                self._reload_models()
        except Exception:
            pass
        # Approval (pet-process local; persisted in pet_settings)
        try:
            self._am.setPermissionMode(self._mode_combo.currentText())
        except Exception:
            pass
        # Pet
        s = self._collectPet()
        savePetSettings(s)
        self._on_pet_applied(s)

    def _applyAndClose(self) -> None:
        self._apply()
        self.accept()
