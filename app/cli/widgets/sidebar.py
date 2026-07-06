"""Sidebar with 5 tabs: Sessions, Workspace, Skills, Memory, Scheduler."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import DirectoryTree, ListItem, ListView, Static

from app.cli.runtime import (
    getMemoryStore, getSchedulerManager, getSessionManager, getSkillRegistry,
    getWorkspaceManager,
)


class SidebarTab(Vertical):
    """Base class for a sidebar tab content."""


class SessionsTab(SidebarTab):
    def compose(self) -> ComposeResult:
        yield ListView(id="session-list")

    def refreshData(self) -> None:
        lv = self.query_one("#session-list", ListView)
        lv.clear()
        sm = getSessionManager()
        cur = sm.current()
        for s in sm.list():
            marker = " ◀" if cur and s.session_id == cur.session_id else ""
            lv.append(ListItem(Static(f"{s.session_id[:8]}  {s.title}{marker}")))

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        """Switch session when an item is selected."""
        from app.cli.runtime import getSessionManager
        sm = getSessionManager()
        # The session id prefix is the first 8 chars of the label
        try:
            text = str(event.item.children[0].renderable) if event.item.children else ""
            sid_prefix = text.strip().split()[0]
            for s in sm.list():
                if s.session_id.startswith(sid_prefix):
                    sm.switch(s.session_id)
                    break
        except Exception:
            pass
        # Refresh conversation + sidebar
        try:
            self.app._refreshConversation()
            self.app._refreshSidebar()
        except Exception:
            pass


class WorkspaceTab(SidebarTab):
    def compose(self) -> ComposeResult:
        yield Static("[no workspace set]", id="ws-placeholder")

    def on_mount(self) -> None:
        self.refreshData()

    def refreshData(self) -> None:
        wm = getWorkspaceManager()
        cur = getSessionManager().current()
        placeholder = self.query_one("#ws-placeholder", Static)
        # Remove any existing DirectoryTree
        for t in self.query(DirectoryTree):
            t.remove()
        if cur is None:
            placeholder.update("[no active session]")
            placeholder.display = True
            return
        ws = wm.getWorkspace(cur.session_id)
        if ws is None:
            placeholder.update("[no workspace set]\n\nUse the set_workspace tool\nor /workspace.")
            placeholder.display = True
            return
        placeholder.display = False
        self.mount(DirectoryTree(str(ws.root_path), id="ws-tree"))


class SkillsTab(SidebarTab):
    def compose(self) -> ComposeResult:
        yield ListView(id="skill-list")

    def refreshData(self) -> None:
        lv = self.query_one("#skill-list", ListView)
        lv.clear()
        reg = getSkillRegistry()
        for s in reg.listAll():
            lv.append(ListItem(Static(f"{s.name}: {s.description[:40]}")))


class MemoryTab(SidebarTab):
    def compose(self) -> ComposeResult:
        yield ListView(id="memory-list")

    def refreshData(self) -> None:
        lv = self.query_one("#memory-list", ListView)
        lv.clear()
        ms = getMemoryStore()
        for m in ms.list():
            lv.append(ListItem(Static(f"{m.memory_id[:8]}  {m.content[:40]}")))


class SchedulerTab(SidebarTab):
    def compose(self) -> ComposeResult:
        yield ListView(id="scheduler-list")

    def refreshData(self) -> None:
        lv = self.query_one("#scheduler-list", ListView)
        lv.clear()
        sm = getSchedulerManager()
        for t in sm.listTasks():
            status = "✓" if t.enabled else "✗"
            lv.append(ListItem(Static(f"[{status}] {t.name}  {t.cron_expression}")))


class CliSidebar(Static):
    """Left sidebar with tabbed panels — pure view over Runtime data."""

    def compose(self) -> ComposeResult:
        from textual.widgets import TabbedContent, TabPane
        with TabbedContent(id="sidebar-tabs"):
            with TabPane("Sessions", id="tab-sessions"):
                yield SessionsTab()
            with TabPane("Workspace", id="tab-workspace"):
                yield WorkspaceTab()
            with TabPane("Skills", id="tab-skills"):
                yield SkillsTab()
            with TabPane("Memory", id="tab-memory"):
                yield MemoryTab()
            with TabPane("Scheduler", id="tab-scheduler"):
                yield SchedulerTab()

    def on_mount(self) -> None:
        self.refreshAll()

    def refreshAll(self) -> None:
        """Refresh every tab from Runtime."""
        for tab in self.query(SidebarTab):
            try:
                tab.refreshData()
            except Exception:
                pass
