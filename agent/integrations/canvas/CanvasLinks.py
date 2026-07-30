"""Canvas assignment link extraction helpers.

The extraction pipeline is deliberately hybrid:

1. deterministic parsing finds concrete links and Canvas file IDs;
2. an optional LLM classifies those candidates semantically;
3. code merges only classifications that refer to known candidate IDs.

The LLM never gets to invent a downloadable ``file_id``.  Download tools still
operate only on validated Canvas file IDs.
"""

from __future__ import annotations

import json
import re
from html import unescape
from typing import Any

from agent.providers.LLMClient import LLMClient
from agent.runtime.Messages import SystemMessage, UserMessage


ALLOWED_LINK_ROLES = {
    "starter_code",
    "requirement_doc",
    "reference_material",
    "submission_template",
    "rubric",
    "external_resource",
    "unknown",
}


_ANCHOR_RE = re.compile(r"<a\b(?P<attrs>[^>]*)>(?P<body>.*?)</a>", re.IGNORECASE | re.DOTALL)
_ATTR_RE = re.compile(
    r"([\w:-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))",
    re.IGNORECASE,
)
_TAG_RE = re.compile(r"<[^>]+>")
_FILE_ID_PATTERNS = (
    re.compile(r"/api/v1/courses/(?P<course_id>\d+)/files/(?P<file_id>\d+)(?:[/?#]|$)"),
    re.compile(r"/courses/(?P<course_id>\d+)/files/(?P<file_id>\d+)(?:[/?#]|$)"),
    re.compile(r"/files/(?P<file_id>\d+)(?:/download)?(?:[/?#]|$)"),
)


def _norm(value: str | None) -> str:
    text = unescape(value or "")
    text = _TAG_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\s+([,.;:!?，。；：！？])", r"\1", text)


def _attrs(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for match in _ATTR_RE.finditer(raw or ""):
        key = match.group(1).lower()
        val = next((g for g in match.groups()[1:] if g is not None), "")
        out[key] = unescape(val)
    return out


def _fileRef(value: str | None) -> tuple[int | None, int | None]:
    if not value:
        return None, None
    value = unescape(value)
    for pattern in _FILE_ID_PATTERNS:
        match = pattern.search(value)
        if match:
            file_id = int(match.group("file_id"))
            course_id = int(match.group("course_id")) if "course_id" in match.groupdict() and match.group("course_id") else None
            return file_id, course_id
    return None, None


def _withoutQuery(value: str | None) -> str | None:
    if not value:
        return None
    return unescape(value).split("?", 1)[0]


def _context(html: str, start: int, end: int) -> str:
    left = max(html.rfind("<p", 0, start), html.rfind("<li", 0, start), html.rfind("<div", 0, start))
    if left < 0:
        left = max(0, start - 240)
    right_candidates = [
        pos for pos in (
            html.find("</p>", end),
            html.find("</li>", end),
            html.find("</div>", end),
        ) if pos >= 0
    ]
    right = min(right_candidates) + 6 if right_candidates else min(len(html), end + 240)
    return _norm(html[left:right])


def _ruleRole(text: str) -> tuple[str, float, str]:
    lower = text.lower()
    if any(key in text for key in ("项目代码", "初始代码", "代码包", "源码")) or any(
        key in lower for key in ("starter", "starter code", "source code", "project code")
    ):
        return "starter_code", 0.82, "规则命中项目代码/代码包语境"
    if any(key in text for key in ("提交要求", "作业要求", "说明", "要求")) or any(
        key in lower for key in ("requirement", "instructions", "readme")
    ):
        return "requirement_doc", 0.72, "规则命中要求/说明语境"
    if any(key in text for key in ("评分", "rubric", "评测")):
        return "rubric", 0.68, "规则命中评分/评测语境"
    if any(key in text for key in ("模板", "template")):
        return "submission_template", 0.70, "规则命中模板语境"
    if any(key in lower for key in (".ppt", ".pdf", "reference")) or any(key in text for key in ("课件", "参考")):
        return "reference_material", 0.62, "规则命中课件/参考资料语境"
    return "unknown", 0.35, "规则只识别到链接，未识别明确用途"


def extractCanvasLinkCandidates(description_html: str, course_id: int) -> list[dict[str, Any]]:
    """Extract concrete link candidates from assignment HTML."""
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for idx, match in enumerate(_ANCHOR_RE.finditer(description_html or ""), start=1):
        attrs = _attrs(match.group("attrs"))
        href = attrs.get("href")
        endpoint = attrs.get("data-api-endpoint")
        text = _norm(match.group("body"))
        title = _norm(attrs.get("title"))
        ctx = _context(description_html, match.start(), match.end())
        file_id, ref_course_id = _fileRef(endpoint)
        if file_id is None:
            file_id, ref_course_id = _fileRef(href)
        key = (str(file_id) if file_id is not None else _withoutQuery(href) or "", text or title)
        if key in seen:
            continue
        seen.add(key)
        role, confidence, reason = _ruleRole(" ".join([ctx, text, title]))
        candidates.append({
            "candidate_id": f"link_{len(candidates) + 1}",
            "kind": "canvas_file" if file_id is not None else "external_link",
            "file_id": file_id,
            "course_id_in_url": ref_course_id,
            "course_id_matches": (ref_course_id == course_id) if ref_course_id is not None else None,
            "link_text": text,
            "title": title,
            "href": _withoutQuery(href),
            "api_endpoint": _withoutQuery(endpoint),
            "context": ctx,
            "rule_role": role,
            "rule_confidence": confidence,
            "rule_reason": reason,
        })
    return candidates


def _jsonFromText(text: str) -> Any:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if fenced:
        try:
            return json.loads(fenced.group(1).strip())
        except json.JSONDecodeError:
            pass
    start = text.find("{")
    end = text.rfind("}")
    if 0 <= start < end:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            return None
    return None


def classifyCanvasLinksWithLLM(
    llm_client: LLMClient,
    *,
    assignment: dict[str, Any],
    candidates: list[dict[str, Any]],
    query: str = "",
) -> dict[str, dict[str, Any]]:
    """Ask the LLM to classify known candidates. Unknown IDs are ignored by callers."""
    slim = [
        {
            "candidate_id": c.get("candidate_id"),
            "kind": c.get("kind"),
            "file_id": c.get("file_id"),
            "link_text": c.get("link_text"),
            "title": c.get("title"),
            "context": c.get("context"),
            "rule_role": c.get("rule_role"),
        }
        for c in candidates
    ]
    prompt = {
        "assignment": {
            "id": assignment.get("id"),
            "name": assignment.get("name"),
            "description_text": assignment.get("description_text"),
            "submission_types": assignment.get("submission_types"),
        },
        "user_query": query,
        "candidates": slim,
        "allowed_roles": sorted(ALLOWED_LINK_ROLES),
        "instructions": (
            "Classify only the provided candidate_id values. Do not invent links, URLs, or file IDs. "
            "Return strict JSON: {\"links\":[{\"candidate_id\":\"link_1\","
            "\"role\":\"starter_code|requirement_doc|reference_material|submission_template|rubric|external_resource|unknown\","
            "\"confidence\":0.0,\"reason\":\"short reason\"}]}"
        ),
    }
    messages = [
        SystemMessage(
            "You classify Canvas assignment links. Output strict JSON only. "
            "Never invent candidate IDs or file IDs."
        ),
        UserMessage(json.dumps(prompt, ensure_ascii=False)),
    ]
    parts: list[str] = []
    for delta in llm_client.chatStream(messages, tool_definitions=None):
        if getattr(delta, "type", "") == "text" and getattr(delta, "text", ""):
            parts.append(delta.text)
    payload = _jsonFromText("".join(parts))
    if not isinstance(payload, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    links = payload.get("links")
    if not isinstance(links, list):
        return {}
    for item in links:
        if not isinstance(item, dict):
            continue
        cid = str(item.get("candidate_id") or "")
        role = str(item.get("role") or "unknown")
        if role not in ALLOWED_LINK_ROLES:
            role = "unknown"
        try:
            confidence = float(item.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0
        out[cid] = {
            "role": role,
            "confidence": max(0.0, min(confidence, 1.0)),
            "reason": str(item.get("reason") or "")[:300],
        }
    return out
