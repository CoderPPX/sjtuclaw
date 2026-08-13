#!/usr/bin/env python3
"""Build a privacy-minimised TJUclaw offline course catalogue.

Usage:
    python scripts/import-tongji-offline-courses.py courses.json ratings.json

The resulting catalogue intentionally keeps only course metadata and aggregated
rating statistics. It never copies review text, reaction identities, or other
per-review data into the application repository.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "tongji" / "wlc.offline.json"


def _text(value: Any) -> str:
    return str(value or "").strip()


def _ratingKey(item: dict[str, Any]) -> tuple[str, str, str]:
    return (_text(item.get("code")), _text(item.get("name")), _text(item.get("teacher")))


def main() -> int:
    if len(sys.argv) != 3:
        print("Usage: import-tongji-offline-courses.py courses.json ratings.json", file=sys.stderr)
        return 2
    courses = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    ratings = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    if not isinstance(courses, list) or not isinstance(ratings, list):
        raise ValueError("Both inputs must contain JSON arrays")

    totals: dict[tuple[str, str, str], list[float]] = defaultdict(lambda: [0.0, 0.0])
    for review in ratings:
        if not isinstance(review, dict) or not isinstance(review.get("course"), dict):
            continue
        try:
            score = float(review.get("rating"))
        except (TypeError, ValueError):
            continue
        if not 0 < score <= 5:
            continue
        course = review["course"]
        key = _ratingKey(course)
        totals[key][0] += score
        totals[key][1] += 1

    compact: list[dict[str, Any]] = []
    for course in courses:
        if not isinstance(course, dict):
            continue
        key = _ratingKey(course)
        aggregate = totals.get(key, [0.0, 0.0])
        embedded = course.get("rating") if isinstance(course.get("rating"), dict) else {}
        embedded_count = int(embedded.get("count") or 0)
        embedded_avg = float(embedded.get("avg") or 0)
        review_count = int(aggregate[1])
        review_avg = round(aggregate[0] / review_count, 2) if review_count else 0
        if review_count < embedded_count:
            review_count, review_avg = embedded_count, embedded_avg
        compact.append({
            "id": course.get("id"), "name": _text(course.get("name")),
            "code": _text(course.get("code")), "department": _text(course.get("department")),
            "teacher": _text(course.get("teacher")), "credit": course.get("credit") or 0,
            "categories": [_text(x) for x in course.get("categories", []) if _text(x)],
            "rating": {"count": review_count, "avg": review_avg},
        })
    compact = [course for course in compact if course["name"]]
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps({
        "format": 1, "generated_at": date.today().isoformat(),
        "source": "用户提供的往年公开课程与评分数据（仅聚合统计）",
        "course_count": len(compact), "courses": compact,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {len(compact)} offline courses to {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
