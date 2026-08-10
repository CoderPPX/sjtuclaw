"""Settings dialog: model switch, approval mode, pet options.

Model switching reuses config/models.json + app.runtime.reloadModels() (same
logic as the web ConfigRouter, in-process). Approval mode and pet options are
stored in data/pet_settings.json (the pet's own prefs; the pet runs unattended
so default is 'full').

Restyled to the nocturne design system: tabbed sections sit in double-bezel
cards with eyebrow labels; buttons are pill primaries/ghosts. All widget
attributes and methods are preserved so PetApp's wiring is unchanged.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QSlider, QTabWidget, QVBoxLayout, QWidget,
)

from agent.approval.ApprovalManager import ApprovalManager
from agent.providers.ModelCatalog import ModelCatalog
from app.pet.PetConfig import PetSettings, loadPetSettings, savePetSettings
from app.pet.Theme import availableThemes

_MODELS_PATH = Path("config/models.json")


def _readModels() -> dict:
    return ModelCatalog(_MODELS_PATH).configDict()


def _eyebrow(text: str) -> QLabel:
    lbl = QLabel(text.upper())
    lbl.setObjectName("eyebrow")
    return lbl


def _sectionTitle(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("sectionTitle")
    return lbl


def _hint(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("hint")
    lbl.setWordWrap(True)
    return lbl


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
        self.resize(480, 460)
        self._am = approval_manager
        self._reload_models = reload_models
        self._on_pet_applied = on_pet_applied

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        title = _sectionTitle("设置")
        layout.addWidget(title)

        tabs = QTabWidget()
        layout.addWidget(tabs, 1)

        # ── Model ──
        model_tab = QWidget()
        mlayout = QVBoxLayout(model_tab)
        mlayout.setContentsMargins(4, 6, 4, 6)
        mlayout.setSpacing(8)
        self._model_combo = QComboBox()
        combo_wrap = QVBoxLayout()
        combo_wrap.setContentsMargins(0, 0, 0, 0)
        combo_wrap.addWidget(_eyebrow("默认模型"))
        combo_wrap.addWidget(self._model_combo)
        combo_wrap.addWidget(_hint("切换后下次对话生效（reloadModels）。"))
        mlayout.addLayout(combo_wrap)
        mlayout.addStretch(1)
        tabs.addTab(model_tab, "模型")

        # ── Approval ──
        appr_tab = QWidget()
        alayout = QVBoxLayout(appr_tab)
        alayout.setContentsMargins(4, 6, 4, 6)
        alayout.setSpacing(8)
        self._mode_combo = QComboBox()
        self._mode_combo.addItems(["full", "accept_edits", "ask", "plan"])
        alayout.addWidget(_eyebrow("审批模式（本宠物进程）"))
        alayout.addWidget(self._mode_combo)
        alayout.addWidget(_hint(
            "full = 全部自动（推荐，宠物无审批UI）\n"
            "accept_edits = 自动批准写操作\n"
            "ask = 每次询问（会阻塞，无UI处理）\n"
            "plan = 只读"))
        alayout.addStretch(1)
        tabs.addTab(appr_tab, "审批")

        # ── Pet ──
        pet_tab = QWidget()
        playout = QVBoxLayout(pet_tab)
        playout.setContentsMargins(4, 6, 4, 6)
        playout.setSpacing(8)
        playout.addWidget(_eyebrow("GIF 路径（留空用内置角色）"))
        self._gif_edit = QLineEdit()
        gif_btn = QPushButton("浏览…")
        gif_btn.setObjectName("ghostBtn")
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self._gif_edit, 1)
        row.addWidget(gif_btn)
        playout.addLayout(row)
        self._on_top_chk = QCheckBox("窗口置顶")
        self._tray_chk = QCheckBox("启动时收入托盘")
        playout.addWidget(self._on_top_chk)
        playout.addWidget(self._tray_chk)
        playout.addWidget(_eyebrow("动画速度"))
        self._speed_slider = QSlider(Qt.Orientation.Horizontal)
        self._speed_slider.setRange(5, 20)
        self._speed_slider.setValue(10)
        playout.addWidget(self._speed_slider)
        playout.addStretch(1)
        tabs.addTab(pet_tab, "宠物")

        # ── Appearance ──
        appear_tab = QWidget()
        aplayout = QVBoxLayout(appear_tab)
        aplayout.setContentsMargins(4, 6, 4, 6)
        aplayout.setSpacing(8)
        self._theme_combo = QComboBox()
        self._theme_display = {"light": "浅色", "nocturne": "深色（nocturne）"}
        for name in availableThemes():
            self._theme_combo.addItem(self._theme_display.get(name, name), name)
        aplayout.addWidget(_eyebrow("主题"))
        aplayout.addWidget(self._theme_combo)
        aplayout.addWidget(_hint("浅色为默认。切换后重启桌宠生效。"))
        aplayout.addStretch(1)
        tabs.addTab(appear_tab, "外观")

        # ── Buttons ──
        btns = QHBoxLayout()
        btns.setContentsMargins(0, 4, 0, 0)
        btns.addStretch(1)
        apply_btn = QPushButton("应用")
        ok_btn = QPushButton("确定")
        ok_btn.setObjectName("primaryBtn")
        cancel_btn = QPushButton("取消")
        cancel_btn.setObjectName("ghostBtn")
        btns.addWidget(apply_btn)
        btns.addWidget(cancel_btn)
        btns.addWidget(ok_btn)
        layout.addLayout(btns)

        ok_btn.clicked.connect(self._applyAndClose)
        apply_btn.clicked.connect(self._apply)
        cancel_btn.clicked.connect(self.reject)
        gif_btn.clicked.connect(self._browseGif)

        self._load()

    def _load(self) -> None:
        try:
            models = _readModels()
            default = models.get("default", {})
            selected_index = 0
            for provider_id, provider in models.get("providers", {}).items():
                for model_name in provider.get("models", {}):
                    self._model_combo.addItem(
                        f"{provider.get('name', provider_id)} · {model_name}",
                        f"{provider_id}\n{model_name}",
                    )
                    if (
                        provider_id == default.get("provider_id")
                        and model_name == default.get("model_name")
                    ):
                        selected_index = self._model_combo.count() - 1
            self._model_combo.setCurrentIndex(selected_index)
        except Exception:
            pass
        try:
            self._mode_combo.setCurrentText(self._am.permissionMode())
        except Exception:
            self._mode_combo.setCurrentText("full")
        s = loadPetSettings()
        self._gif_edit.setText(s.gif_path)
        self._on_top_chk.setChecked(s.always_on_top)
        self._tray_chk.setChecked(s.start_in_tray)
        self._speed_slider.setValue(int(s.animation_speed * 10))
        self._theme_combo.setCurrentIndex(
            max(0, self._theme_combo.findData(s.theme)))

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
            theme=self._theme_combo.currentData() or "light",
            position=loadPetSettings().position,
        )

    def _apply(self) -> None:
        # Model
        try:
            models = _readModels()
            selected = str(self._model_combo.currentData() or "").split("\n", 1)
            if len(selected) == 2:
                provider_id, model_name = selected
                models["default"] = {
                    "provider_id": provider_id,
                    "model_name": model_name,
                }
                ModelCatalog(_MODELS_PATH).replace(models, persist=True)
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
