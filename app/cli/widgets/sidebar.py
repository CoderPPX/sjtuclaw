"""Sidebar with 6 tabs: Sessions, Workspace, Skills, Memory, Scheduler, Logs."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import DirectoryTree, ListItem, ListView, RichLog, Static

from app.cli.runtime import (
    getMemoryStore, getSchedulerManager, getSessionManager, getSkillRegistry,
    getWorkspaceManager,
)
from app.cli.widgets.log_bus import getLogBus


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
        sm = getSessionManager()
        try:
            child = event.item.children[0] if event.item.children else None
            text = str(getattr(child, "renderable", "")) if child else str(event.item)
            sid_prefix = text.strip().split()[0]
            for s in sm.list():
                if s.session_id.startswith(sid_prefix):
                    sm.switch(s.session_id)
                    break
        except Exception:
            pass
        self.app._refreshConversation()
        self.app._refreshSidebar()


class WorkspaceTab(SidebarTab):
    def compose(self) -> ComposeResult:
        yield Static("[no workspace set]", id="ws-placeholder")

    def on_mount(self) -> None:
        self.refreshData()

    def refreshData(self) -> None:
        wm = getWorkspaceManager()
        cur = getSessionManager().current()
        placeholder = self.query_one("#ws-placeholder", Static)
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
    """Memory grouped: User Memory / Summary / Pinned."""

    def compose(self) -> ComposeResult:
        yield ListView(id="memory-list")

    def refreshData(self) -> None:
        lv = self.query_one("#memory-list", ListView)
        lv.clear()
        ms = getMemoryStore()
        sm = getSessionManager()
        cur = sm.current()

        lv.append(ListItem(Static("─ User Memory ─", classes="section-header")))
        memories = ms.list()
        if not memories:
            lv.append(ListItem(Static("  (none)")))
        for m in memories:
            lv.append(ListItem(Static(f"  {m.memory_id[:8]}  {m.content[:40]}")))

        lv.append(ListItem(Static("─ Summary ─", classes="section-header")))
        if cur and cur.summary and not cur.summary.is_empty:
            text = cur.summary.content[:80]
            lv.append(ListItem(Static(f"  {text}")))
        else:
            lv.append(ListItem(Static("  (no summary)")))

        lv.append(ListItem(Static("─ Pinned ─", classes="section-header")))
        lv.append(ListItem(Static("  (none)")))


class SchedulerTab(SidebarTab):
    """Scheduler grouped: Pending / Running / Finished."""

    def compose(self) -> ComposeResult:
        yield ListView(id="scheduler-list")

    def refreshData(self) -> None:
        lv = self.query_one("#scheduler-list", ListView)
        lv.clear()
        sm = getSchedulerManager()
        tasks = sm.listTasks()

        lv.append(ListItem(Static("─ Pending ─", classes="section-header")))
        pending = [t for t in tasks if t.enabled]
        if not pending:
            lv.append(ListItem(Static("  (none)")))
        for t in pending:
            lv.append(ListItem(Static(f"  ✓ {t.name}  {t.cron_expression}")))

        lv.append(ListItem(Static("─ Running ─", classes="section-header")))
        lv.append(ListItem(Static("  (none)")))  # Runtime has no running state

        lv.append(ListItem(Static("─ Finished ─", classes="section-header")))
        finished = [t for t in tasks if not t.enabled]
        if not finished:
            lv.append(ListItem(Static("  (none)")))
        for t in finished:
            lv.append(ListItem(Static(f"  ✗ {t.name}  {t.cron_expression}")))


class LogsTab(SidebarTab):
    """Live log view fed by the CLI log bus."""

    def compose(self) -> ComposeResult:
        yield RichLog(id="log-view", highlight=False, markup=True)

    def on_mount(self) -> None:
        # Replay buffered logs then subscribe
        bus = getLogBus()
        rl = self.query_one("#log-view", RichLog)
        for line in bus.buffer:
            rl.write(line)
        bus.subscribe(lambda line: self.app.call_from_thread(rl.write, line))

    def refreshData(self) -> None:
        pass  # logs stream live


class CliSidebar(Static):
    """Left sidebar — pure view over Runtime data."""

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
            with TabPane("Logs", id="tab-logs"):
                yield LogsTab()

    def on_mount(self) -> None:
        self.refreshAll()

    def refreshAll(self) -> None:
        for tab in self.query(SidebarTab):
            try:
                tab.refreshData()
            except Exception:
                pass
