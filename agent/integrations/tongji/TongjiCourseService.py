"""Public, read-only course discovery for TJUclaw.

The public YOURTJ community is an optional planning source linked from
tongji.icu.  It is not Tongji's enrolment system: this service never logs in,
selects courses, or claims that a recommendation satisfies a degree plan.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx


class TongjiCourseError(Exception):
    pass


class TongjiCourseService:
    DIRECTORY_URL = "https://www.tongji.icu/"
    COMMUNITY_URL = "https://xk.yourtj.de/"
    COURSE_API_URL = "https://jcourse.yourtj.de/api/courses"

    # Prefer the portable release folder (current working directory), then
    # source/bundle-relative data for development and frozen builds.
    OFFLINE_CATALOG_PATH = Path("data") / "tongji" / "wlc.offline.json"

    def __init__(
        self,
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
        offline_catalog_path: Path | None = None,
    ) -> None:
        self._client = httpx.Client(
            timeout=timeout,
            headers={"User-Agent": "TJUclaw/0.1 course planning"},
            transport=transport,
        )
        default_catalog = self.OFFLINE_CATALOG_PATH
        if not default_catalog.is_file():
            default_catalog = Path(__file__).resolve().parents[3] / "data" / "tongji" / "wlc.offline.json"
        self._offline_catalog_path = offline_catalog_path or default_catalog
        self._offline_courses: list[dict[str, Any]] | None = None

    def close(self) -> None:
        self._client.close()

    @staticmethod
    def _items(payload: Any) -> list[dict[str, Any]]:
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        if isinstance(payload, dict):
            for key in ("courses", "data", "items", "results"):
                value = payload.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
        return []

    @staticmethod
    def _text(item: dict[str, Any], *keys: str) -> str:
        for key in keys:
            value = item.get(key)
            if isinstance(value, list):
                value = " / ".join(str(part) for part in value if part)
            if value is not None and str(value).strip():
                return str(value).strip()
        return ""

    def _offlineItems(self) -> list[dict[str, Any]]:
        """Read the bundled historical catalogue lazily and fail closed.

        The catalogue carries only course metadata and rating aggregates, never
        original comments or reviewer information.  A missing/corrupt optional
        catalogue must not make online planning unavailable.
        """
        if self._offline_courses is not None:
            return self._offline_courses
        try:
            payload = json.loads(self._offline_catalog_path.read_text(encoding="utf-8"))
            raw = payload.get("courses", []) if isinstance(payload, dict) else []
            self._offline_courses = [item for item in raw if isinstance(item, dict)]
        except (OSError, json.JSONDecodeError):
            self._offline_courses = []
        return self._offline_courses

    @staticmethod
    def _number(value: Any) -> float:
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    def _normalise(self, item: dict[str, Any], relevance: float, *, source: str) -> dict[str, Any] | None:
        name = self._text(item, "name", "course_name", "courseName", "title")
        if not name:
            return None
        rating = item.get("rating")
        if isinstance(rating, dict):
            score_value, reviews_value = rating.get("avg"), rating.get("count")
        else:
            score_value = item.get("score", item.get("average_rating"))
            reviews_value = item.get("review_count", item.get("reviewCount", item.get("comments_count")))
        categories = item.get("categories", [])
        if not isinstance(categories, list):
            categories = [categories] if categories else []
        return {
            "id": item.get("id", item.get("course_id")), "name": name,
            "code": self._text(item, "course_code", "courseCode", "code"),
            "teacher": self._text(item, "teacher", "teachers", "instructor"),
            "department": self._text(item, "department", "college", "school"),
            "categories": [str(value) for value in categories if str(value).strip()],
            "credit": item.get("credit", 0), "rating": self._number(score_value),
            "review_count": int(self._number(reviews_value)), "relevance": relevance,
            "data_source": source,
        }

    def _offlineCandidates(self, major: str) -> list[dict[str, Any]]:
        query = major.lower().strip()
        terms = [term for term in query.replace("与", " ").replace("和", " ").split() if len(term) >= 2]
        # Chinese degree names are usually not space-separated. Use useful
        # substrings too, but do not require the exact full programme name to
        # occur in a historical department label.
        if len(query) >= 2:
            terms.extend(query[index:index + 2] for index in range(len(query) - 1))
        candidates: list[dict[str, Any]] = []
        for item in self._offlineItems():
            blob = " ".join((
                self._text(item, "name"), self._text(item, "code"),
                self._text(item, "teacher"), self._text(item, "department"),
                self._text(item, "categories"),
            )).lower()
            hits = sum(1 for term in set(terms) if term and term in blob)
            if query in blob:
                relevance = 150.0
            elif hits:
                relevance = 50.0 + min(hits, 5) * 18.0
            else:
                continue
            candidate = self._normalise(item, relevance, source="offline_history")
            if candidate:
                candidates.append(candidate)
        return candidates

    @staticmethod
    def _simulation(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Create a transparent, time-free course combination simulation."""
        groups = [
            ("基础/必修", ("专业基础", "专业必修", "公共基础"), 2),
            ("专业拓展", ("专业选修",), 2),
            ("通识平衡", ("通识", "人文", "社会", "科学", "工程"), 2),
        ]
        used: set[tuple[str, str]] = set()
        plan: list[dict[str, Any]] = []
        for label, tags, take in groups:
            selected: list[dict[str, Any]] = []
            for item in candidates:
                category_text = " / ".join(item.get("categories", []))
                identity = (item.get("code") or item["name"], item.get("teacher") or "")
                if identity in used or not any(tag in category_text for tag in tags):
                    continue
                selected.append(item)
                used.add(identity)
                if len(selected) == take:
                    break
            if selected:
                plan.append({"label": label, "courses": selected})
        return plan

    def search(self, major: str, year: int, limit: int = 12) -> dict[str, Any]:
        clean_major = major.strip()
        if not clean_major:
            raise TongjiCourseError("专业名称不能为空")
        if year < 1900 or year > 2100:
            raise TongjiCourseError("年份需介于 1900 和 2100 之间")
        try:
            response = self._client.get(
                self.COURSE_API_URL,
                params={"page": 1, "limit": max(1, min(int(limit), 30)), "q": clean_major},
            )
            response.raise_for_status()
            raw_items = self._items(response.json())
        except (httpx.HTTPError, ValueError) as exc:
            # The source is supplemental. A usable plan with source links is
            # still more helpful than failing the entire workbench.
            raw_items = []
            source_note = f"课程社区暂时不可用：{exc}"
        else:
            source_note = "课程候选来自 YOURTJ 公开选课社区。"

        candidates: list[dict[str, Any]] = []
        for item in raw_items:
            blob = " ".join((self._text(item, "name"), self._text(item, "course_code", "code"), self._text(item, "teacher"), self._text(item, "department"))).lower()
            relevance = 100 if clean_major.lower() in blob else 55
            candidate = self._normalise(item, relevance, source="online_community")
            if candidate:
                candidates.append(candidate)
        using_offline = not candidates
        if using_offline:
            candidates = self._offlineCandidates(clean_major)
            if candidates:
                source_note += "；以下为离线往年课程与汇总评分模拟推荐。"
            else:
                source_note += "；本机离线课程目录中也未找到匹配项。"
        candidates.sort(key=lambda value: (
            value["relevance"],
            value["rating"], value["review_count"],
        ), reverse=True)
        chosen = candidates[:max(1, min(int(limit), 30))]
        return {
            "major": clean_major,
            "year": year,
            "sources": {
                "directory_url": self.DIRECTORY_URL,
                "community_url": self.COMMUNITY_URL,
                "official_selection_url": self.DIRECTORY_URL,
            },
            "source_note": source_note,
            "offline": using_offline,
            "recommendations": chosen,
            "simulated_plan": self._simulation(chosen) if using_offline else [],
            "guidance": [
                "先核对本专业培养方案、先修课和学分要求。",
                "将公开评价作为参考，再在同济官方选课页面确认课表、容量和最终选课结果。",
                "本工具只生成方案，不会登录或代替你提交选课。",
                "离线模拟不含开课时间、容量或实际学分；仅用于断网时筛选往年候选。" if using_offline else "在线结果仍需以本学期官方开课信息为准。",
            ],
        }
