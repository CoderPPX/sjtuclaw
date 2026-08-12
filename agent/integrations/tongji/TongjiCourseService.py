"""Public, read-only course discovery for TJUclaw.

The public YOURTJ community is an optional planning source linked from
tongji.icu.  It is not Tongji's enrolment system: this service never logs in,
selects courses, or claims that a recommendation satisfies a degree plan.
"""

from __future__ import annotations

from typing import Any

import httpx


class TongjiCourseError(Exception):
    pass


class TongjiCourseService:
    DIRECTORY_URL = "https://www.tongji.icu/"
    COMMUNITY_URL = "https://xk.yourtj.de/"
    COURSE_API_URL = "https://jcourse.yourtj.de/api/courses"

    def __init__(self, timeout: float = 10.0, transport: httpx.BaseTransport | None = None) -> None:
        self._client = httpx.Client(
            timeout=timeout,
            headers={"User-Agent": "TJUclaw/0.1 course planning"},
            transport=transport,
        )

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
            name = self._text(item, "name", "course_name", "courseName", "title")
            code = self._text(item, "course_code", "courseCode", "code")
            teacher = self._text(item, "teacher", "teachers", "instructor")
            department = self._text(item, "department", "college", "school")
            score_value = item.get("rating", item.get("score", item.get("average_rating")))
            reviews_value = item.get("review_count", item.get("reviewCount", item.get("comments_count")))
            blob = " ".join((name, code, teacher, department)).lower()
            relevance = 100 if clean_major.lower() in blob else 55
            if name:
                candidates.append({
                    "id": item.get("id", item.get("course_id")),
                    "name": name,
                    "code": code,
                    "teacher": teacher,
                    "department": department,
                    "rating": score_value,
                    "review_count": reviews_value,
                    "relevance": relevance,
                })
        candidates.sort(key=lambda value: (
            value["relevance"],
            float(value["rating"]) if str(value.get("rating", "")).replace(".", "", 1).isdigit() else 0,
            int(value["review_count"]) if str(value.get("review_count", "")).isdigit() else 0,
        ), reverse=True)
        return {
            "major": clean_major,
            "year": year,
            "sources": {
                "directory_url": self.DIRECTORY_URL,
                "community_url": self.COMMUNITY_URL,
                "official_selection_url": self.DIRECTORY_URL,
            },
            "source_note": source_note,
            "recommendations": candidates[:max(1, min(int(limit), 30))],
            "guidance": [
                "先核对本专业培养方案、先修课和学分要求。",
                "将公开评价作为参考，再在同济官方选课页面确认课表、容量和最终选课结果。",
                "本工具只生成方案，不会登录或代替你提交选课。",
            ],
        }
