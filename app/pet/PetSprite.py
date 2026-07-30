"""Animated drawn mascot for the desktop pet (no external asset needed).

A small lobster-ish blob (nod to SJTUClaw's mascot) with blinking eyes,
antennae and claws, drawn with QPainter and animated by a QTimer. Supports a
GIF override: if ``data/pet.gif`` exists, it is played via QMovie instead.
"""

from __future__ import annotations

import math
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, QRectF, QPointF
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QLabel, QWidget

_GIF_PATH = Path("data/pet.gif")


class PetSprite(QWidget):
    """Animated mascot: QMovie GIF if available, else a drawn creature."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(120, 120)
        self._t: int = 0
        self._status: str = "idle"  # idle | thinking
        self._movie = None
        if _GIF_PATH.is_file():
            from PyQt6.QtGui import QMovie
            self._movie = QMovie(str(_GIF_PATH))
            self._movie.setScaledSize(self.size())
            self._movie.frameChanged.connect(self.update)
            self._movie.start()
        else:
            self._timer = QTimer(self)
            self._timer.timeout.connect(self._tick)
            self._timer.start(80)

    def setStatus(self, status: str) -> None:
        self._status = status
        self.update()

    def setSpeed(self, speed: float) -> None:
        """Scale animation speed (1.0 = default 80ms interval)."""
        if hasattr(self, "_timer"):
            self._timer.setInterval(max(10, int(80 / max(speed, 0.1))))

    def _tick(self) -> None:
        self._t += 1
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._movie is not None:
            p.drawPixmap(0, 0, self._movie.currentPixmap())
            if self._status == "thinking":
                self._drawThinking(p)
            return
        self._drawCreature(p)

    def _drawCreature(self, p: QPainter) -> None:
        w, h = self.width(), self.height()
        bob = math.sin(self._t * 0.15) * (4 if self._status == "idle" else 8)
        blink = (self._t % 42) < 4
        cx, cy = w / 2, h / 2 + bob

        # Soft ground shadow for haptic depth (shrinks as the body bobs up).
        lift = (4 if self._status == "idle" else 8)
        shadow_w = 44 - lift + bob
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 70))
        p.drawEllipse(QRectF(cx - shadow_w / 2, h - 16, shadow_w, 9))

        # Antennae
        p.setPen(QPen(QColor("#c0392b"), 2))
        p.drawLine(QPointF(cx - 10, cy - 22), QPointF(cx - 16, cy - 34))
        p.drawLine(QPointF(cx + 10, cy - 22), QPointF(cx + 16, cy - 34))

        # Body
        p.setBrush(QBrush(QColor("#e74c3c")))
        p.setPen(QPen(QColor("#c0392b"), 1))
        p.drawEllipse(QRectF(cx - 26, cy - 22, 52, 44))

        # Claws
        p.setBrush(QBrush(QColor("#e74c3c")))
        p.drawEllipse(QRectF(cx - 34, cy - 2, 12, 10))
        p.drawEllipse(QRectF(cx + 22, cy - 2, 12, 10))

        # Eyes
        for ex in (-10, 10):
            if blink:
                p.setPen(QPen(QColor("#222"), 2))
                p.drawLine(QPointF(cx + ex - 4, cy - 4), QPointF(cx + ex + 4, cy - 4))
            else:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(QColor("#ffffff")))
                p.drawEllipse(QPointF(cx + ex, cy - 4), 5, 6)
                p.setBrush(QBrush(QColor("#222222")))
                p.drawEllipse(QPointF(cx + ex, cy - 4), 2, 2.5)

        if self._status == "thinking":
            self._drawThinking(p)

    def _drawThinking(self, p: QPainter) -> None:
        p.setPen(QPen(QColor("#333333"), 1))
        p.setFont(QFont("IBM Plex Sans", 10))
        p.drawText(QRectF(self.width() / 2 - 18, 6, 36, 14),
                   Qt.AlignmentFlag.AlignCenter, "…")
