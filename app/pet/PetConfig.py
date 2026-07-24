"""Pet-specific settings (data/pet_settings.json), with defaults if missing."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
import json

PET_SETTINGS_PATH = Path("data/pet_settings.json")


@dataclass
class PetSettings:
    gif_path: str = ""
    always_on_top: bool = True
    start_in_tray: bool = False
    animation_speed: float = 1.0
    approval_mode: str = "full"  # pet runs unattended by default


def loadPetSettings() -> PetSettings:
    if not PET_SETTINGS_PATH.is_file():
        return PetSettings()
    try:
        raw = json.loads(PET_SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return PetSettings()
    if not isinstance(raw, dict):
        return PetSettings()
    return PetSettings(
        gif_path=str(raw.get("gif_path", "")),
        always_on_top=bool(raw.get("always_on_top", True)),
        start_in_tray=bool(raw.get("start_in_tray", False)),
        animation_speed=float(raw.get("animation_speed", 1.0)),
        approval_mode=str(raw.get("approval_mode", "full")),
    )


def savePetSettings(s: PetSettings) -> None:
    PET_SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    PET_SETTINGS_PATH.write_text(
        json.dumps(asdict(s), ensure_ascii=False, indent=2), encoding="utf-8"
    )
