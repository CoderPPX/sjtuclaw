"""Minimal, read-only SJTU grades and class schedule tools.

Only explicit business fields cross the tool boundary. Upstream identity and
framework metadata must never become native tool returns or persisted history.
"""
from __future__ import annotations

import asyncio
import json
import math
import re
from typing import Annotated, Any, Literal

from pydantic import Field
from pydantic_ai import RunContext, ToolFailed
from pydantic_ai.toolsets import FunctionToolset

from agent.integrations.sjtu.JwxtClient import JwxtError, SEMESTER_CODES
from agent.runtime.RunDeps import PydanticRunDeps

Semester = Literal["fall", "spring", "summer"]
AcademicYear = Annotated[int, Field(strict=True, ge=1)]
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _text(value: Any) -> str:
    return str(value).strip() if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""


def _number(value: Any) -> int | float | None:
    text = _text(value)
    try:
        number = float(text)
    except ValueError:
        return None
    if not math.isfinite(number):
        return None
    return int(number) if number.is_integer() else number


def _grade(row: dict[str, Any]) -> dict[str, Any]:
    grade = _text(row.get("cj"))
    note = _text(row.get("cjbz"))
    if note not in {"", "无", "正常", "--", "-"} and note not in grade:
        grade = f"{grade}（{note}）" if grade else note
    # bzxx describes data entry rather than a grade status; unknown flags
    # (including cjsfzf) are not translated or used to infer validity/GPA.
    return {
        "course_code": _text(row.get("kch")),
        "course_name": _text(row.get("kcmc")),
        "credits": _number(row.get("xf")),
        "grade": grade,
        "gpa": _number(row.get("jd")),
    }


def _schedule(row: dict[str, Any]) -> dict[str, Any]:
    notes = [_text(row.get("xkbz"))] if _text(row.get("xkbz")) else []
    weekday: str | None = None
    day = _text(row.get("xqj"))
    if day in {str(i) for i in range(1, 8)}:
        weekday = _WEEKDAYS[int(day) - 1]
    else:
        label = _text(row.get("xqjmc"))
        chinese_days = {f"星期{char}": _WEEKDAYS[i] for i, char in enumerate("一二三四五六日")}
        chinese_days["星期天"] = "sunday"
        weekday = chinese_days.get(label)
        if weekday is None and (day or label):
            notes.append(f"原始星期：{label or day}")
    periods = next((_text(row.get(key)) for key in ("jcs", "jcor", "jc") if _text(row.get(key))), "")
    periods = periods.removesuffix("节").strip()
    weeks = _text(row.get("zcd")) or None
    time: dict[str, Any] = {"weekday": weekday, "periods": periods or None, "weeks": weeks}
    if notes:
        time["note"] = "；".join(dict.fromkeys(notes))
    teacher_text = _text(row.get("jsxm"))
    # xm is also the student's name in identity-bearing records. Only use
    # this legacy teacher field when an instructor identity is present and
    # no student identity accompanies it. Ambiguity must not leak a student.
    if not teacher_text and (row.get("jgh") or row.get("jgh_id")) and not (row.get("xh") or row.get("xh_id")):
        teacher_text = _text(row.get("xm"))
    teachers = list(dict.fromkeys(name.strip() for name in re.split(r"[;；,，、]+", teacher_text) if name.strip()))
    classroom = _text(row.get("cdmc"))
    if classroom in {"不排教室", "未排教室", "待定", "--", "-"}:
        classroom = ""
    return {
        "course_code": _text(row.get("kch")),
        "course_name": _text(row.get("kcmc")),
        "teachers": teachers,
        "time": time,
        "classroom": {"name": classroom or None, "campus": _text(row.get("xqmc")) or None},
    }


def _client(ctx: RunContext[PydanticRunDeps]) -> Any:
    client = ctx.deps.jwxt_client
    if client is None:
        raise ToolFailed("教务系统未配置;请打开 设置→认证 完成 jAccount 登录")
    return client


def _normalizeTerm(academic_year: int, semester: Semester) -> tuple[int, int]:
    if isinstance(academic_year, bool) or not isinstance(academic_year, int) or academic_year < 1:
        raise ValueError("academic_year must be a positive integer (academic year's starting year)")
    if semester not in SEMESTER_CODES:
        raise ValueError("semester must be fall, spring, or summer")
    return academic_year, SEMESTER_CODES[semester]


def buildAsyncJwxtToolset() -> FunctionToolset:
    """Read-only 教务 tools with no raw identity or framework fields."""
    toolset = FunctionToolset(id="jwxt-async")

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def get_class_schedule(
        ctx: RunContext[PydanticRunDeps], academic_year: AcademicYear, semester: Semester
    ) -> str:
        """Get the signed-in student's SJTU class schedule for an academic term.

        academic_year is the starting year: 2025 means 2025-2026.
        semester must be fall, spring, or summer.
        Each entry is one scheduled class; the same course may appear multiple times.
        Returns course_code, course_name, teachers, time, and classroom (name/campus).
        time.weekday is monday through sunday or null. time.periods contains class
        period numbers such as "5-8", not clock hours. time.weeks preserves teaching
        weeks such as "1-15周(单)" (odd weeks). Null means unspecified.
        Check time.note for virtual scheduling or other timing exceptions.
        """
        try:
            client = _client(ctx)
            year, code = _normalizeTerm(academic_year, semester)
            rows = await asyncio.to_thread(client.getTimetable, year, code)
            return json.dumps([_schedule(row) for row in rows], ensure_ascii=False, separators=(",", ":"))
        except (JwxtError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    @toolset.tool(metadata={'modes': ['chat', 'session']})
    async def get_course_grades(
        ctx: RunContext[PydanticRunDeps], academic_year: AcademicYear, semester: Semester
    ) -> str:
        """Get the signed-in student's SJTU course grades for an academic term.

        academic_year is the starting year: 2025 means 2025-2026.
        semester must be fall, spring, or summer. Fetches all upstream pages;
        fails rather than returning a partial set when pagination fails.
        Returns course_code, course_name, credits, grade, and gpa only.
        grade is a string including special statuses such as absence/withdrawal;
        empty means no grade or status supplied. gpa is the individual course's
        grade point, not an overall average. Missing numeric values are null.
        Repeated course codes are separate records, not duplicates to discard.
        If the harness marks the result truncated=true, it is not a complete set
        for GPA analysis.
        """
        try:
            client = _client(ctx)
            year, code = _normalizeTerm(academic_year, semester)
            rows = await asyncio.to_thread(client.getGrades, year, code)
            return json.dumps([_grade(row) for row in rows], ensure_ascii=False, separators=(",", ":"))
        except (JwxtError, TypeError, ValueError) as error:
            raise ToolFailed(str(getattr(error, "message", error))) from error

    return toolset
