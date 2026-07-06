"""Sidebar with tabbed content."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Static, TabbedContent, TabPane, ListView, ListItem, Label, Tree

from app.cli.runtime import (
    getSessionManager, getSkillRegistry, getMemoryStore,
    getSchedulerManager, getWorkspaceManager,
)


class SessionsTab(Static):
    def compose(self) -> ComposeResult:
        yield ListView(id="session-list")

    def refresh_sessions(self) -> None:
        lv = self.query_one("#session-list", ListView)
        lv.clear()
        sm = getSessionManager()
        cur = sm.current()
        for s in sm.list():
            marker = " ◀" if s.session_id == cur.session_id else ""
            lv.append(ListItem(Label(f"{s.title}{marker}")))


class WorkspaceTab(Static):
    def compose(self) -> ComposeResult:
        yield Static("Workspace will appear here", id="ws-tree")


class SkillsTab(Static):
    def compose(self) -> ComposeResult:
        yield ListView(id="skill-list")

    def refresh_skills(self) -> None:
        lv = self.query_one("#skill-list", ListView)
        lv.clear()
        reg = getSkillRegistry()
        for s in reg.listAll():
            lv.append(ListItem(Label(f"{s.name}: {s.description[:30]}")))


class MemoryTab(Static):
    def compose(self) -> ComposeResult:
        yield ListView(id="memory-list")

    def refresh_memories(self) -> None:
        lv = self.query_one("#memory-list", ListView)
        lv.clear()
        ms = getMemoryStore()
        for m in ms.list():
            lv.append(ListItem(Label(f"{m.content[:40]}")))


class SchedulerTab(Static):
    def compose(self) -> ComposeResult:
        yield ListView(id="scheduler-list")

    def refresh_tasks(self) -> None:
        lv = self.query_one("#scheduler-list", ListView)
        lv.clear()
        sm = getSchedulerManager()
        for t in sm.listTasks():
            status = "✓" if t.enabled else "✗"
            lv.append(ListItem(Label(f"[{status}] {t.name}: {t.cron_expression}")))


class CliSidebar(Static):
    """Left sidebar with tabbed panels."""

    def compose(self) -> ComposeResult:
        with TabbedContent(id="sidebar-tabs"):
            with TabPane("Sessions", id="tab-sessions"):
                yield SessionsTab()
            with TabPane("Skills", id="tab-skills"):
                yield SkillsTab()
            with TabPane("Memory", id="tab-memory"):
                yield MemoryTab()
            with TabPane("Scheduler", id="tab-scheduler"):
                yield SchedulerTab()

    def refresh_all(self) -> None:
        for child in self.query(SessionsTab):
            child.refresh_sessions()
        for child in self.query(SkillsTab):
            child.refresh_skills()
        for child in self.query(MemoryTab):
            child.refresh_memories()
        for child in self.query(SchedulerTab):
            child.refresh_tasks()
