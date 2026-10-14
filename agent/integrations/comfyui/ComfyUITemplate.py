"""Workflow template loading, binding validation, and graph patching.

A template is an API-format ComfyUI graph (``{node_id: {class_type,
inputs, _meta}}``) plus the binding manifest from config/comfyui.json.
Patching copies the template and overwrites declared inputs only; unknown
graph structure is never touched, so the same tool serves any pipeline the
user binds.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent.integrations.comfyui.ComfyUIConfig import (
    BINDING_LATENT,
    BINDING_NEGATIVE,
    BINDING_OUTPUT,
    BINDING_PROMPT,
    BINDING_REFS,
    BINDING_SAMPLER,
    ComfyUITemplateConfig,
)


class ComfyUITemplateError(Exception):
    """Raised when a template graph is missing/unreadable or violates its
    binding manifest. Surfaces at registration time, not mid-generation."""


@dataclass(frozen=True)
class LoadedTemplate:
    config: ComfyUITemplateConfig
    graph: dict[str, dict[str, Any]]


def loadTemplate(config: ComfyUITemplateConfig) -> LoadedTemplate:
    """Read the template's API-format graph and validate the bindings."""
    path = Path(config.path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ComfyUITemplateError(
            f"template {config.name!r}: cannot read {config.path}: {error}"
        ) from error
    except json.JSONDecodeError as error:
        raise ComfyUITemplateError(
            f"template {config.name!r}: {config.path} is not valid JSON: {error}"
        ) from error
    if isinstance(raw, dict) and isinstance(raw.get("prompt"), dict):
        raw = raw["prompt"]  # tolerate whole-request exports
    if not isinstance(raw, dict) or not raw:
        raise ComfyUITemplateError(
            f"template {config.name!r}: {config.path} is not an API-format graph "
            "(export via ComfyUI 'Export (API)')"
        )
    for node_id, node in raw.items():
        if not isinstance(node, dict) or "class_type" not in node:
            raise ComfyUITemplateError(
                f"template {config.name!r}: node {node_id!r} has no class_type"
            )
    problems = validateBindings(config, raw)
    if problems:
        raise ComfyUITemplateError(
            f"template {config.name!r}: binding problems: " + "; ".join(problems)
        )
    return LoadedTemplate(config=config, graph=raw)


def validateBindings(config: ComfyUITemplateConfig, graph: dict[str, dict[str, Any]]) -> list[str]:
    """Return human-readable problems; empty list means the manifest fits."""
    problems: list[str] = []
    for key, binding in config.bindings.items():
        node_id = binding["node"]
        node = graph.get(node_id)
        if node is None:
            problems.append(f"{key}: node {node_id!r} not in graph")
            continue
        inputs = node.get("inputs") or {}
        if key in (BINDING_PROMPT, BINDING_NEGATIVE):
            if binding["input"] not in inputs:
                problems.append(f"{key}: node {node_id!r} has no input {binding['input']!r}")
        elif key == BINDING_SAMPLER:
            for name in ("steps", "cfg", "seed", "sampler_name", "scheduler", "denoise"):
                if name not in inputs:
                    problems.append(f"{key}: sampler node {node_id!r} has no input {name!r}")
            for name in binding.get("fixed") or {}:
                if name not in inputs:
                    problems.append(
                        f"{key}: sampler node {node_id!r} has no fixed input {name!r}"
                    )
        elif key == BINDING_LATENT:
            for name in ("width", "height"):
                if name not in inputs:
                    problems.append(f"{key}: latent node {node_id!r} has no input {name!r}")
            if binding.get("batch_input") and binding["batch_input"] not in inputs:
                problems.append(
                    f"{key}: latent node {node_id!r} has no input {binding['batch_input']!r}"
                )
            switch = binding.get("mode_switch")
            if switch and switch["node"] not in graph:
                problems.append(f"{key}: mode_switch node {switch['node']!r} not in graph")
            if switch and switch["input"] not in (graph.get(switch["node"]) or {}).get("inputs", {}):
                problems.append(
                    f"{key}: mode_switch node {switch['node']!r} has no input {switch['input']!r}"
                )
        elif key == BINDING_REFS:
            if binding.get("resolution_input") and binding["resolution_input"] not in inputs:
                problems.append(
                    f"{key}: node {node_id!r} has no input {binding['resolution_input']!r}"
                )
    return problems


def buildGraph(
    template: LoadedTemplate,
    *,
    prompt: str,
    negative_prompt: str | None = None,
    reference_filenames: list[str] | None = None,
    steps: int | None = None,
    cfg: float | None = None,
    seed: int | None = None,
    sampler_name: str | None = None,
    scheduler: str | None = None,
    denoise: float | None = None,
    width: int | None = None,
    height: int | None = None,
    batch_size: int | None = None,
    ref_resolution: int | None = None,
) -> dict[str, dict[str, Any]]:
    """Copy the template graph and overwrite the bound inputs.

    Only provided values are patched; everything else keeps the template's
    own widget values. Reference images become new ``LoadImage`` nodes wired
    into the refs binding node's ``image_N`` slots (or the binding's prefix).
    """
    config = template.config
    bindings = config.bindings
    graph = copy.deepcopy(template.graph)

    prompt_binding = bindings[BINDING_PROMPT]
    graph[prompt_binding["node"]]["inputs"][prompt_binding["input"]] = str(prompt)

    negative_binding = bindings.get(BINDING_NEGATIVE)
    if negative_binding and negative_prompt is not None:
        graph[negative_binding["node"]]["inputs"][negative_binding["input"]] = str(negative_prompt)

    refs_binding = bindings.get(BINDING_REFS)
    reference_filenames = reference_filenames or []
    if refs_binding:
        if len(reference_filenames) > refs_binding["max"]:
            raise ComfyUITemplateError(
                f"template {config.name!r}: {len(reference_filenames)} reference images "
                f"exceed the template's max of {refs_binding['max']}"
            )
        refs_node = graph[refs_binding["node"]]["inputs"]
        prefix = refs_binding["input_prefix"]
        for index, filename in enumerate(reference_filenames, start=1):
            loader_id = f"claw_ref_{index}"
            graph[loader_id] = {
                "class_type": "LoadImage",
                "inputs": {"image": filename},
                "_meta": {"title": f"Claw Reference Image {index}"},
            }
            refs_node[f"{prefix}{index}"] = [loader_id, 0]
        if refs_binding.get("resolution_input") and ref_resolution is not None:
            refs_node[refs_binding["resolution_input"]] = int(ref_resolution)
        mode_switch = (bindings.get(BINDING_LATENT) or {}).get("mode_switch")
        if mode_switch:
            value = mode_switch["with_refs"] if reference_filenames else mode_switch["without_refs"]
            graph[mode_switch["node"]]["inputs"][mode_switch["input"]] = value

    sampler_binding = bindings.get(BINDING_SAMPLER)
    if sampler_binding:
        sampler_node = graph[sampler_binding["node"]]["inputs"]
        for name, value in (
            ("steps", steps), ("cfg", cfg), ("seed", seed),
            ("sampler_name", sampler_name), ("scheduler", scheduler),
            ("denoise", denoise),
        ):
            if value is not None:
                if name not in sampler_node:
                    raise ComfyUITemplateError(
                        f"template {config.name!r}: sampler node has no input {name!r}"
                    )
                sampler_node[name] = value
        # Template-pinned values win over model-provided ones: they carry the
        # pipeline's sampling semantics (e.g. Qwen-Image-Edit requires
        # denoise=1.0 - references enter via conditioning, not the init latent).
        for name, value in (sampler_binding.get("fixed") or {}).items():
            if name not in sampler_node:
                raise ComfyUITemplateError(
                    f"template {config.name!r}: sampler node has no input {name!r}"
                )
            sampler_node[name] = value

    latent_binding = bindings.get(BINDING_LATENT)
    if latent_binding:
        latent_node = graph[latent_binding["node"]]["inputs"]
        for name, value in (("width", width), ("height", height)):
            if value is not None:
                if name not in latent_node:
                    raise ComfyUITemplateError(
                        f"template {config.name!r}: latent node has no input {name!r}"
                    )
                latent_node[name] = int(value)
        batch_input = latent_binding.get("batch_input")
        if batch_input and batch_size is not None:
            if batch_input not in latent_node:
                raise ComfyUITemplateError(
                    f"template {config.name!r}: latent node has no input {batch_input!r}"
                )
            latent_node[batch_input] = int(batch_size)

    for node_id in config.strip_nodes:
        graph.pop(node_id, None)
    return graph
