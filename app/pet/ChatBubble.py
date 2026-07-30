"""High-end chat panel for the desktop pet.

A frameless, translucent, rounded floating panel that floats beside the mascot.
It carries the project's "nocturne" design language into Qt: an ethereal-glass
card with a soft ambient glow, a floating header island, a double-bezel
transcript of haptic rounded message bubbles (assistant bubbles render
GitHub-flavoured Markdown), and a pill composer with a circular primary send
action.

Public API is preserved from the legacy ``ChatBubble`` so ``PetApp`` keeps
working: ``appendUser / appendDelta / finishTurn / appendError / setBusy /
isBusy`` plus a new ``clear()`` (replaces the old ``_output.clear()`` reach-in).

Rendering notes
---------------
* Qt rich text cannot draw rounded bubble backgrounds, so each bubble is a real
  ``MessageCard`` (QFrame, QSS border-radius) wrapping an auto-height
  ``MarkdownView`` that renders the Markdown body.
* No ``QGraphicsDropShadowEffect`` is attached to the card or bubbles: such an
  effect caches the whole subtree as a pixmap and recomposites on every child
  repaint, which would jank streaming text. The floating shadow is painted
  statically in the root's ``paintEvent`` (only repaints with the window).
"""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import (
    QPoint, QPointF, QPropertyAnimation, QRect, QRectF, Qt, QTimer, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QGuiApplication, QPainter, QPainterPath, QPen, QRadialGradient,
)
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QScrollArea,
    QSizePolicy, QTextBrowser, QVBoxLayout, QWidget,
)

from app.pet.Theme import (
    EASE_OUT, TEXT, ACCENT, ACCENT_RGB, GLOW_RGB, INK_RGB,
    ASST_BORDER, ASST_BUBBLE, CANVAS_ALT, ERROR_BORDER,
    ERROR_BUBBLE, USER_BORDER, USER_BUBBLE, displayFont, documentStyleSheet,
    markdownToHtml,
)

_RENDER_THROTTLE_MS = 60  # batch streamed deltas so Markdown re-parses at most this often
_BUBBLE_MAX_WIDTH = 380   # cap so bubbles hug content instead of spanning the panel
_INPUT_MIN_H = 80         # composer input min height (single line + breathing room)
_INPUT_MAX_H = 200        # cap auto-growth so the transcript stays visible


def _cardQss(bg: str, border: str, radius: int = 15) -> str:
    return (
        f"QFrame#bubble {{ background: {bg}; border: 1px solid {border};"
        f" border-radius: {radius}px; }}"
    )


class MarkdownView(QTextBrowser):
    """Auto-height, transparent rich-text view that renders Markdown.

    The surrounding ``MessageCard`` paints the rounded bubble; this view renders
    only the Markdown body and resizes itself to the document height so the card
    hugs its content.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setOpenExternalLinks(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setLineWrapMode(QTextBrowser.LineWrapMode.WidgetWidth)
        self.setReadOnly(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("QTextBrowser { background: transparent; border: none; }")
        self.viewport().setAutoFillBackground(False)
        self.document().setDefaultStyleSheet(documentStyleSheet())
        self.document().documentLayout().documentSizeChanged.connect(self._adjustHeight)

    def setMarkdownText(self, md: str, streaming: bool = False) -> None:
        body = markdownToHtml(md)
        if streaming:
            body += f"<span style='color:{ACCENT}; font-weight:600'>▍</span>"
        self.document().setDefaultStyleSheet(documentStyleSheet())
        self.setHtml(body)
        QTimer.singleShot(0, self._adjustHeight)  # layout updates async

    def setPlain(self, text: str) -> None:
        import html as _html

        self.setHtml(
            f"<p style='margin:0; white-space:pre-wrap'>{_html.escape(text)}</p>"
        )
        QTimer.singleShot(0, self._adjustHeight)

    def _adjustHeight(self, *_args) -> None:
        h = int(self.document().size().height()) + 2
        if h > 0:
            self.setFixedHeight(h)

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        super().resizeEvent(event)
        QTimer.singleShot(0, self._adjustHeight)


class MessageCard(QFrame):
    """A single rounded message bubble (user / assistant / error)."""

    def __init__(self, role: str, text: str = "") -> None:
        super().__init__()
        self.setObjectName("bubble")
        self._role = role
        self._buffer: str = text
        self._streaming: bool = False
        self.setMaximumWidth(_BUBBLE_MAX_WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

        self._view = MarkdownView()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(13, 9, 13, 11)
        layout.setSpacing(0)
        layout.addWidget(self._view)

        self._applyRoleStyle()

        if role == "assistant":
            self._render_timer = QTimer(self)
            self._render_timer.setSingleShot(True)
            self._render_timer.setInterval(_RENDER_THROTTLE_MS)
            self._render_timer.timeout.connect(self._render)
            self._streaming = True
            self._render()
        else:
            self._view.setPlain(text)

    def _applyRoleStyle(self) -> None:
        if self._role == "user":
            self.setStyleSheet(_cardQss(USER_BUBBLE, USER_BORDER))
        elif self._role == "assistant":
            self.setStyleSheet(_cardQss(ASST_BUBBLE, ASST_BORDER))
        else:
            self.setStyleSheet(_cardQss(ERROR_BUBBLE, ERROR_BORDER))

    def appendDelta(self, text: str) -> None:
        """Accumulate a streamed fragment; re-render is throttled."""
        self._buffer += text
        if not self._render_timer.isActive():
            self._render_timer.start()

    def finalize(self) -> None:
        self._streaming = False
        self._render_timer.stop()
        self._render()

    def _render(self) -> None:
        self._view.setMarkdownText(self._buffer, streaming=self._streaming)


class InputBox(QPlainTextEdit):
    """Multi-line input; Ctrl+Enter emits submitted(text).

    Auto-grows with its content between ``_INPUT_MIN_H`` and ``_INPUT_MAX_H``
    instead of a fixed cramped height, then collapses back to the minimum when
    the text is sent/cleared.
    """

    submitted = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setPlaceholderText("输入消息，Ctrl+Enter 发送…")
        self.setFixedHeight(_INPUT_MIN_H)
        self.textChanged.connect(self._adjustHeight)
        # documentSizeChanged fires after the layout pass (incl. wrapping once
        # shown); textChanged covers the immediate keystroke case.
        self.document().documentLayout().documentSizeChanged.connect(self._adjustHeight)

    def _adjustHeight(self, *_args) -> None:
        # QPlainTextEdit's document size can be stale before the first layout
        # pass, so take the larger of the laid-out height and a block-count
        # estimate (always available); both account for content growth.
        lh = self.fontMetrics().lineSpacing()
        doc_h = int(self.document().documentLayout().documentSize().height())
        blocks_h = self.document().blockCount() * lh
        h = max(doc_h, blocks_h) + 20  # +frame/margins slack
        self.setFixedHeight(max(_INPUT_MIN_H, min(_INPUT_MAX_H, h)))

    def keyPressEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
            event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            text = self.toPlainText().strip()
            if text:
                self.submitted.emit(text)
                self.clear()  # textChanged -> _adjustHeight collapses back to min
            return
        super().keyPressEvent(event)


class _ChatCard(QFrame):
    """The rounded glass card that fills the window; paints the ambient glow."""

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt override)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0, 0, self.width(), self.height())

        clip = QPainterPath()
        clip.addRoundedRect(r, 22, 22)
        p.setClipPath(clip)
        p.fillPath(clip, QColor(CANVAS_ALT))

        # Ethereal radial glows (mint top-left, indigo bottom-right).
        g1 = QRadialGradient(QPointF(self.width() * 0.18, self.height() * 0.12), self.width() * 0.7)
        g1.setColorAt(0.0, QColor(*ACCENT_RGB, 26))
        g1.setColorAt(1.0, QColor(*ACCENT_RGB, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g1))
        p.drawRect(r.toRect())

        g2 = QRadialGradient(QPointF(self.width() * 0.9, self.height() * 0.9), self.width() * 0.8)
        g2.setColorAt(0.0, QColor(*GLOW_RGB, 22))
        g2.setColorAt(1.0, QColor(*GLOW_RGB, 0))
        p.setBrush(QBrush(g2))
        p.drawRect(r.toRect())

        # Hairline border.
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(*INK_RGB, 24), 1))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 22, 22)


class ChatBubble(QWidget):
    def __init__(self, on_send: Callable[[str], None]) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setWindowTitle("SJTUClaw 桌宠")
        self.resize(460, 620)
        self.setMinimumSize(400, 520)

        self._on_send = on_send
        self._busy = False
        self._drag_offset: QPoint | None = None
        self._current_assistant: MessageCard | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        self._card = _ChatCard()
        root.addWidget(self._card)

        card_layout = QVBoxLayout(self._card)
        card_layout.setContentsMargins(16, 14, 16, 16)
        card_layout.setSpacing(12)
        card_layout.addWidget(self._buildHeader())
        card_layout.addWidget(self._buildTranscript(), 1)
        card_layout.addWidget(self._buildComposer())

        # Entry animation: fade + slight rise (opacity + window pos only).
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(280)
        self._fade.setEasingCurve(EASE_OUT)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._slide = QPropertyAnimation(self, b"pos", self)
        self._slide.setDuration(320)
        self._slide.setEasingCurve(EASE_OUT)

    # ── Builders ─────────────────────────────────────────────────────────────
    def _buildHeader(self) -> QWidget:
        header = QFrame()
        header.setObjectName("headerPill")
        h = QHBoxLayout(header)
        h.setContentsMargins(14, 8, 8, 8)
        h.setSpacing(10)

        title = QLabel("SJTUClaw")
        title.setFont(displayFont(14))
        title.setStyleSheet(f"color: {TEXT};")
        h.addWidget(title)

        self._status = QLabel("● 就绪")
        self._status.setObjectName("statusPill")
        self._setStatusStyle("idle")
        h.addWidget(self._status)
        h.addStretch(1)

        close = QPushButton("✕")
        close.setObjectName("iconBtn")
        close.setFixedSize(30, 30)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(self.hide)
        h.addWidget(close)

        header.installEventFilter(self)
        self._header = header
        return header

    def _setStatusStyle(self, state: str) -> None:
        # Toggle via a dynamic property + repolish so the global QSS rule
        # (QLabel#statusPill) stays the single source of styling.
        self._status.setProperty("state", state)
        self._status.style().unpolish(self._status)
        self._status.style().polish(self._status)
        self._status.setText("◐ 思考中…" if state == "busy" else "● 就绪")

    def _buildTranscript(self) -> QWidget:
        # Double-bezel: outer shell (hairline + padding) wrapping an inner core.
        shell = QFrame()
        shell.setObjectName("cardShell")
        core = QFrame()
        core.setObjectName("cardCore")
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(6, 6, 6, 6)
        shell_layout.addWidget(core)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._transcript = QWidget()
        self._transcript.setStyleSheet("background: transparent;")
        self._msg_layout = QVBoxLayout(self._transcript)
        self._msg_layout.setContentsMargins(10, 10, 10, 10)
        self._msg_layout.setSpacing(10)
        self._msg_layout.addStretch(1)
        self._scroll.setWidget(self._transcript)

        core_layout = QVBoxLayout(core)
        core_layout.setContentsMargins(2, 2, 2, 2)
        core_layout.addWidget(self._scroll)
        return shell

    def _buildComposer(self) -> QWidget:
        composer = QFrame()
        composer.setObjectName("composer")
        c = QHBoxLayout(composer)
        c.setContentsMargins(12, 10, 10, 10)
        c.setSpacing(10)

        self._input = InputBox()
        self._input.setStyleSheet("QPlainTextEdit { background: transparent; border: none; }")
        c.addWidget(self._input, 1)

        self._send_btn = QPushButton("➤")
        self._send_btn.setObjectName("primaryBtn")
        self._send_btn.setFixedSize(42, 42)
        self._send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._send_btn.setToolTip("发送 (Ctrl+Enter)")
        c.addWidget(self._send_btn)

        self._send_btn.clicked.connect(self._send)
        self._input.submitted.connect(self._send)
        return composer

    # ── Public API (preserved) ───────────────────────────────────────────────
    def appendUser(self, text: str) -> None:
        self._addCard(MessageCard("user", text))

    def appendDelta(self, text: str) -> None:
        if self._current_assistant is None:
            self._current_assistant = MessageCard("assistant", "")
            self._addCard(self._current_assistant)
        self._current_assistant.appendDelta(text)
        self._scrollBottom()

    def finishTurn(self) -> None:
        if self._current_assistant is not None:
            self._current_assistant.finalize()
            self._current_assistant = None
        self.setBusy(False)

    def appendError(self, message: str) -> None:
        self._addCard(MessageCard("error", message))
        self._current_assistant = None
        self.setBusy(False)

    def setBusy(self, busy: bool) -> None:
        self._busy = busy
        self._send_btn.setEnabled(not busy)
        self._input.setEnabled(not busy)
        self._setStatusStyle("busy" if busy else "idle")

    def isBusy(self) -> bool:
        return self._busy

    def clear(self) -> None:
        """Clear the transcript (replaces the legacy ``_output.clear()``)."""
        self._current_assistant = None
        while self._msg_layout.count() > 1:  # keep the trailing stretch
            item = self._msg_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    # ── Internals ────────────────────────────────────────────────────────────
    def _addCard(self, card: MessageCard) -> None:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        if card._role == "user":
            row.addStretch(1)
            row.addWidget(card, 0, Qt.AlignmentFlag.AlignRight)
        else:
            row.addWidget(card, 0, Qt.AlignmentFlag.AlignLeft)
            row.addStretch(1)
        container = QWidget()
        container.setLayout(row)
        container.setStyleSheet("background: transparent;")
        self._msg_layout.insertWidget(self._msg_layout.count() - 1, container)
        self._scrollBottom()

    def _scrollBottom(self) -> None:
        QTimer.singleShot(0, lambda: self._scroll.verticalScrollBar().setValue(
            self._scroll.verticalScrollBar().maximum()
        ))

    def _send(self) -> None:
        if self._busy:
            return
        text = self._input.toPlainText().strip()
        if not text:
            return
        self._input.clear()
        self.appendUser(text)
        self.setBusy(True)
        self._on_send(text)

    # ── Window behaviour: drag, entry motion, shadow ─────────────────────────
    def eventFilter(self, obj, event):  # noqa: N802 (Qt override)
        if obj is self._header:
            t = event.type()
            if t == event.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                if QGuiApplication.platformName() == "wayland":
                    wh = self.windowHandle()
                    if wh is not None:
                        wh.startSystemMove()
                else:
                    self._drag_offset = (
                        event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                    )
            elif t == event.Type.MouseMove and self._drag_offset is not None:
                self.move(event.globalPosition().toPoint() - self._drag_offset)
            elif t == event.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                self._drag_offset = None
        return super().eventFilter(obj, event)

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt override)
        # Static soft shadow in the translucent margin ring around the card.
        # Painted here (not via QGraphicsDropShadowEffect on the card) so it
        # never recomposites during streaming.
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        m = self.layout().contentsMargins()
        card_rect = QRectF(m.left(), m.top(), self.width() - m.left() - m.right(),
                           self.height() - m.top() - m.bottom())
        for i in range(6, 0, -1):
            inset = -i
            alpha = int(34 * (1 - (i - 1) / 6))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, alpha))
            p.drawRoundedRect(card_rect.adjusted(inset, inset, -inset, -inset), 22 + i, 22 + i)

    def showEvent(self, event):  # noqa: N802 (Qt override)
        super().showEvent(event)
        self.setWindowOpacity(0.0)
        start = self.pos() + QPoint(0, 12)
        self._slide.setStartValue(start)
        self._slide.setEndValue(self.pos())
        self._fade.start()
        self._slide.start()
