"""ComfyUI integration configuration - config/comfyui.json.

Optional config: when absent the runtime starts normally without image
generation (same discipline as search.json / mcp.json). Each entry under
``templates`` pairs one API-format workflow JSON (exported from the ComfyUI
UI via ``Export (API)``) with a binding manifest that maps the standard
``generate_image`` parameter groups onto that graph's nodes. Adding a new
workflow means adding a file plus a manifest entry - no code changes.

The committed ``config/comfyui.example.json`` documents the schema; the real
``config/comfyui.json`` stays local (gitignored) like every other config.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json

COMFYUI_CONFIG_PATH = Path("config/comfyui.json")

#: Standard binding keys - each maps one ``generate_image`` parameter group
#: onto a node of the template graph.
BINDING_PROMPT = "prompt"
BINDING_NEGATIVE = "negative"
BINDING_REFS = "refs"
BINDING_SAMPLER = "sampler"
BINDING_LATENT = "latent"
BINDING_OUTPUT = "output"

_BINDING_KEYS = (
    BINDING_PROMPT, BINDING_NEGATIVE, BINDING_REFS,
    BINDING_SAMPLER, BINDING_LATENT, BINDING_OUTPUT,
)
#: A template must at least expose a prompt hook and an output node.
_REQUIRED_BINDING_KEYS = frozenset({BINDING_PROMPT, BINDING_OUTPUT})
#: Inputs a sampler ``fixed`` map may pin (seed is excluded on purpose: the
#: tool always sets it, and a pinned seed is a reproducibility footgun).
_SAMPLER_INPUTS = ("steps", "cfg", "sampler_name", "scheduler", "denoise")


class ComfyUIConfigError(Exception):
    """Raised when config/comfyui.json is present but malformed."""


def _stringMap(raw: object, what: str) -> dict:
    if not isinstance(raw, dict):
        raise ComfyUIConfigError(f"comfyui.json: {what} must be an object")
    return raw


def _parseModeSwitch(raw: object) -> dict:
    switch = _stringMap(raw, "latent.mode_switch")
    for key in ("node", "input", "with_refs", "without_refs"):
        if key not in switch:
            raise ComfyUIConfigError(
                f"comfyui.json: latent.mode_switch is missing '{key}'"
            )
    if not isinstance(switch["with_refs"], (str, bool)) or not isinstance(
        switch["without_refs"], (str, bool)
    ):
        raise ComfyUIConfigError(
            "comfyui.json: latent.mode_switch.with_refs/without_refs must be "
            "string or boolean values (use the template's own widget style, "
            "e.g. \"True\"/\"False\")"
        )
    return switch


def _parseBinding(key: str, raw: object) -> dict:
    binding = _stringMap(raw, f"bindings.{key}")
    node = binding.get("node")
    if not isinstance(node, str) or not node.strip():
        raise ComfyUIConfigError(f"comfyui.json: bindings.{key}.node must be a non-empty string")
    parsed: dict = {"node": node}
    if key in (BINDING_PROMPT, BINDING_NEGATIVE):
        inp = binding.get("input")
        if not isinstance(inp, str) or not inp.strip():
            raise ComfyUIConfigError(
                f"comfyui.json: bindings.{key}.input must be a non-empty string"
            )
        parsed["input"] = inp
    if key == BINDING_REFS:
        prefix = binding.get("input_prefix", "image_")
        if not isinstance(prefix, str) or not prefix:
            raise ComfyUIConfigError("comfyui.json: bindings.refs.input_prefix must be a non-empty string")
        parsed["input_prefix"] = prefix
        try:
            parsed["max"] = int(binding.get("max", 16))
        except (TypeError, ValueError) as e:
            raise ComfyUIConfigError("comfyui.json: bindings.refs.max must be an integer") from e
        if parsed["max"] < 1:
            raise ComfyUIConfigError("comfyui.json: bindings.refs.max must be >= 1")
        resolution_input = binding.get("resolution_input")
        if resolution_input is not None:
            if not isinstance(resolution_input, str) or not resolution_input.strip():
                raise ComfyUIConfigError("comfyui.json: bindings.refs.resolution_input must be a string")
            parsed["resolution_input"] = resolution_input
    if key == BINDING_SAMPLER:
        fixed = binding.get("fixed")
        if fixed is not None:
            if not isinstance(fixed, dict):
                raise ComfyUIConfigError("comfyui.json: bindings.sampler.fixed must be an object")
            unknown = sorted(set(fixed) - set(_SAMPLER_INPUTS))
            if unknown:
                raise ComfyUIConfigError(
                    f"comfyui.json: bindings.sampler.fixed has unknown keys {unknown} "
                    f"(pinnable: {list(_SAMPLER_INPUTS)})"
                )
            parsed["fixed"] = dict(fixed)
    if key == BINDING_LATENT:
        batch_input = binding.get("batch_input", "batch_size")
        if not isinstance(batch_input, str) or not batch_input.strip():
            raise ComfyUIConfigError("comfyui.json: bindings.latent.batch_input must be a string")
        parsed["batch_input"] = batch_input
        if "mode_switch" in binding and binding["mode_switch"] is not None:
            parsed["mode_switch"] = _parseModeSwitch(binding["mode_switch"])
    return parsed


@dataclass(frozen=True)
class ComfyUITemplateConfig:
    """One workflow template: graph JSON path + binding manifest."""

    name: str
    path: str
    description: str = ""
    bindings: dict[str, dict] = field(default_factory=dict)
    #: Node ids to drop before submission (frontend-only preview nodes such
    #: as ImageCompare that the server may not implement).
    strip_nodes: tuple[str, ...] = ()


def _parseTemplate(name: str, raw: object) -> ComfyUITemplateConfig:
    entry = _stringMap(raw, f"templates.{name}")
    path = entry.get("path")
    if not isinstance(path, str) or not path.strip():
        raise ComfyUIConfigError(f"comfyui.json: templates.{name}.path must be a non-empty string")
    bindings_raw = entry.get("bindings")
    if not isinstance(bindings_raw, dict):
        raise ComfyUIConfigError(f"comfyui.json: templates.{name}.bindings must be an object")
    unknown = sorted(set(bindings_raw) - set(_BINDING_KEYS))
    if unknown:
        raise ComfyUIConfigError(
            f"comfyui.json: templates.{name} has unknown binding keys {unknown} "
            f"(known: {list(_BINDING_KEYS)})"
        )
    missing = _REQUIRED_BINDING_KEYS - set(bindings_raw)
    if missing:
        raise ComfyUIConfigError(
            f"comfyui.json: templates.{name} is missing required binding keys {sorted(missing)}"
        )
    bindings = {key: _parseBinding(key, value) for key, value in bindings_raw.items()}
    strip_raw = entry.get("strip_nodes", [])
    if not isinstance(strip_raw, list) or not all(isinstance(x, str) for x in strip_raw):
        raise ComfyUIConfigError(f"comfyui.json: templates.{name}.strip_nodes must be a list of node ids")
    return ComfyUITemplateConfig(
        name=name,
        path=path,
        description=str(entry.get("description", "")),
        bindings=bindings,
        strip_nodes=tuple(strip_raw),
    )


@dataclass(frozen=True)
class ComfyUIConfig:
    base_url: str
    templates: dict[str, ComfyUITemplateConfig]
    timeout_seconds: float = 300.0
    poll_interval_seconds: float = 2.0
    max_reference_images: int = 4
    max_batch_size: int = 8
    default_template: str = ""

    @property
    def hasTemplates(self) -> bool:
        return bool(self.templates)

    def template(self, name: str | None) -> ComfyUITemplateConfig | None:
        if name:
            return self.templates.get(name)
        fallback = self.default_template or next(iter(self.templates), "")
        return self.templates.get(fallback)


def loadComfyUIConfig() -> ComfyUIConfig | None:
    """Load config/comfyui.json. Returns None when the file is absent.

    A present-but-malformed file raises ``ComfyUIConfigError`` (strict, per
    project config discipline); a missing file is a normal "not configured"
    state.
    """
    if not COMFYUI_CONFIG_PATH.is_file():
        return None
    try:
        raw = json.loads(COMFYUI_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise ComfyUIConfigError(f"{COMFYUI_CONFIG_PATH} is not valid JSON: {e}")
    root = _stringMap(raw, "top level")
    base_url = root.get("base_url")
    if not isinstance(base_url, str) or not base_url.strip():
        raise ComfyUIConfigError("comfyui.json: base_url must be a non-empty string")
    templates_raw = root.get("templates")
    if not isinstance(templates_raw, dict) or not templates_raw:
        raise ComfyUIConfigError("comfyui.json: templates must be a non-empty object")
    templates: dict[str, ComfyUITemplateConfig] = {}
    for name, entry in templates_raw.items():
        templates[str(name)] = _parseTemplate(str(name), entry)
    default_template = str(root.get("default_template", ""))
    if default_template and default_template not in templates:
        raise ComfyUIConfigError(
            f"comfyui.json: default_template {default_template!r} is not in templates"
        )
    try:
        timeout_seconds = float(root.get("timeout_seconds", 300))
        poll_interval_seconds = float(root.get("poll_interval_seconds", 2))
        max_reference_images = int(root.get("max_reference_images", 4))
        max_batch_size = int(root.get("max_batch_size", 8))
    except (TypeError, ValueError) as e:
        raise ComfyUIConfigError(f"comfyui.json: invalid numeric field: {e}") from e
    if timeout_seconds <= 0 or poll_interval_seconds <= 0:
        raise ComfyUIConfigError("comfyui.json: timeout_seconds/poll_interval_seconds must be > 0")
    if max_reference_images < 1 or max_batch_size < 1:
        raise ComfyUIConfigError("comfyui.json: max_reference_images/max_batch_size must be >= 1")
    return ComfyUIConfig(
        base_url=base_url.strip().rstrip("/"),
        templates=templates,
        timeout_seconds=timeout_seconds,
        poll_interval_seconds=poll_interval_seconds,
        max_reference_images=max_reference_images,
        max_batch_size=max_batch_size,
        default_template=default_template,
    )
