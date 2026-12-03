"""State-driven black and silver AI orb for AURA.

The widget is painted with Qt primitives instead of image assets: the black
core stays glossy while a silver field around it flows, rotates, reacts to
microphone level, and changes tempo with the real assistant state.
"""

from __future__ import annotations

import enum
import math
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from aura.ui.theme import Theme


class OrbState(enum.Enum):
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    WORKING = "working"
    SPEAKING = "speaking"
    SUCCESS = "success"
    ERROR = "error"
    STOPPED = "stopped"


class LivingOrbWidget(QWidget):
    """Lightweight fluid orb whose motion follows the current AURA state."""

    clicked = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(420, 180)
        self.setSizeIncrement(QSize(10, 10))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._state = OrbState.IDLE
        self._status_text = "Ready"
        self._task_name = ""
        self._phase = 0.0
        self._rotation = 0.0
        self._audio_level = 0.0
        self._smoothed_level = 0.0
        self._success_timer = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._on_tick)
        self._timer.start(25)

    @property
    def state(self) -> OrbState:
        return self._state

    def set_state(self, state: OrbState, status_text: Optional[str] = None, task_name: str = "") -> None:
        self._state = state
        self._task_name = task_name
        if status_text is not None:
            self._status_text = status_text
        else:
            self._status_text = {
                OrbState.IDLE: "Ready",
                OrbState.LISTENING: "Listening...",
                OrbState.THINKING: "Thinking...",
                OrbState.WORKING: f"Working on {task_name}..." if task_name else "Working...",
                OrbState.SPEAKING: "Speaking...",
                OrbState.SUCCESS: "Task completed",
                OrbState.ERROR: "Action failed",
                OrbState.STOPPED: "Stopped",
            }.get(state, "Ready")
        if state == OrbState.SUCCESS:
            self._success_timer = 1.8
        self.update()

    def set_audio_level(self, level: float) -> None:
        self._audio_level = max(0.0, min(1.0, float(level)))

    def _on_tick(self) -> None:
        self._phase = (self._phase + 0.08) % (math.pi * 200.0)
        if self._state == OrbState.LISTENING:
            target = self._audio_level
        elif self._state == OrbState.SPEAKING:
            target = 0.42 + math.sin(self._phase * 2.3) * 0.22
        else:
            target = 0.07
        self._smoothed_level += (target - self._smoothed_level) * 0.22
        speeds = {
            OrbState.IDLE: 0.20,
            OrbState.LISTENING: 0.65,
            OrbState.THINKING: 1.35,
            OrbState.WORKING: 2.20,
            OrbState.SPEAKING: 1.05,
            OrbState.SUCCESS: 0.55,
            OrbState.ERROR: 0.35,
            OrbState.STOPPED: 0.0,
        }
        self._rotation = (self._rotation + speeds[self._state]) % 360.0
        if self._state == OrbState.SUCCESS:
            self._success_timer -= 0.025
            if self._success_timer <= 0:
                self.set_state(OrbState.IDLE)
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        cx = self.width() / 2.0
        cy = (self.height() - 28.0) / 2.0
        radius = min(32.0, max(22.0, min(self.width() * 0.10, (self.height() - 34.0) * 0.23)))
        activity = self._activity()
        self._draw_atmosphere(painter, cx, cy, radius, activity)
        self._draw_liquid_ribbon(painter, cx, cy, radius, activity, front=False)
        self._draw_core(painter, cx, cy, radius)
        self._draw_liquid_ribbon(painter, cx, cy, radius, activity, front=True)
        self._draw_glitch_fragments(painter, cx, cy, radius, activity)
        self._draw_status(painter, cx, self.height() - 7)

    def _activity(self) -> float:
        base = {
            OrbState.IDLE: 0.12, OrbState.LISTENING: 0.55, OrbState.THINKING: 0.62,
            OrbState.WORKING: 0.92, OrbState.SPEAKING: 0.68, OrbState.SUCCESS: 0.72,
            OrbState.ERROR: 0.34, OrbState.STOPPED: 0.04,
        }[self._state]
        if self._state in {OrbState.LISTENING, OrbState.SPEAKING}:
            base *= 0.55 + self._smoothed_level * 0.9
        return min(1.0, base)

    @staticmethod
    def _silver(alpha: int, value: int = 220) -> QColor:
        shade = max(0, min(255, value))
        return QColor(shade, shade, shade, max(0, min(255, alpha)))

    def _draw_atmosphere(self, painter: QPainter, cx: float, cy: float, radius: float, activity: float) -> None:
        spread = radius * (2.4 + activity * 1.15)
        gradient = QRadialGradient(QPointF(cx, cy), spread)
        glow = int(18 + activity * 38)
        if self._state == OrbState.SUCCESS:
            glow += int(max(0.0, self._success_timer) * 18)
        gradient.setColorAt(0.0, self._silver(glow, 230))
        gradient.setColorAt(0.45, self._silver(int(glow * 0.34), 185))
        gradient.setColorAt(1.0, self._silver(0, 150))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(gradient))
        painter.drawEllipse(QPointF(cx, cy), spread, spread)

    def _draw_liquid_ribbon(
        self, painter: QPainter, cx: float, cy: float, radius: float, activity: float, *, front: bool
    ) -> None:
        """Paint the video-inspired horizontal liquid-metal wave.

        The back pass is drawn before the black core and the front pass after
        it, which creates the illusion that one reflective ribbon is wrapping
        around the sphere without introducing circular rings.
        """
        points = 100
        left = cx - radius * 1.75
        right = cx + radius * 1.75
        centre: list[QPointF] = []
        half_widths: list[float] = []
        layer_count = 6
        for layer in range(layer_count):
            centre.clear()
            half_widths.clear()
            layer_offset = (layer - 1) * radius * 0.055 * (0.7 + activity)
            for index in range(points + 1):
                t = index / points
                x = left + (right - left) * t
                envelope = math.sin(math.pi * t) ** 0.30
                wave = math.sin(t * math.pi * 1.25 + self._phase * 0.72 + layer * 0.38)
                wave += math.sin(t * math.pi * 3.1 - self._phase * 0.35 + layer) * 0.18
                y = cy + layer_offset + wave * radius * (0.15 + activity * 0.15)
                if front:
                    y -= math.sin(t * math.pi) * radius * 0.025
                centre.append(QPointF(x, y))
                half_widths.append(envelope * radius * (0.21 + activity * 0.16))

            upper: list[QPointF] = []
            lower: list[QPointF] = []
            for index, point in enumerate(centre):
                before = centre[max(0, index - 1)]
                after = centre[min(points, index + 1)]
                dx = after.x() - before.x()
                dy = after.y() - before.y()
                length = max(1.0, math.hypot(dx, dy))
                nx, ny = -dy / length, dx / length
                half = half_widths[index]
                upper.append(QPointF(point.x() + nx * half, point.y() + ny * half))
                lower.append(QPointF(point.x() - nx * half, point.y() - ny * half))

            ribbon = QPainterPath()
            ribbon.moveTo(upper[0])
            for point in upper[1:]:
                ribbon.lineTo(point)
            for point in reversed(lower):
                ribbon.lineTo(point)
            ribbon.closeSubpath()

            if not front:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(self._silver(int(26 + activity * 28 - layer * 4), 125 + layer * 12)))
                painter.drawPath(ribbon)
                painter.setPen(QPen(self._silver(int(42 + activity * 40 - layer * 5), 190 + layer * 12), 0.9,
                                    Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(ribbon)
                continue

            # A vertical chrome gradient gives each front-facing layer a soft
            # reflection like the reference video.
            # Paint a broad, low-alpha silver bloom first to make the ribbon
            # glow softly without turning it into a circular neon ring.
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(self._silver(int(24 + activity * 46), 235), 8.0 + activity * 5.0,
                                Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawPath(ribbon)
            gradient = QLinearGradient(0, cy - radius * 0.3, 0, cy + radius * 0.3)
            gradient.setColorAt(0.0, self._silver(8, 110))
            gradient.setColorAt(0.28, self._silver(int(38 + activity * 42), 205 + layer * 8))
            gradient.setColorAt(0.46, self._silver(int(94 + activity * 55), 245))
            gradient.setColorAt(0.56, self._silver(int(126 + activity * 60), 255))
            gradient.setColorAt(0.76, self._silver(int(30 + activity * 38), 175 + layer * 12))
            gradient.setColorAt(1.0, self._silver(5, 100))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(gradient))
            painter.drawPath(ribbon)

            highlight = QPainterPath()
            for index, point in enumerate(centre):
                if index == 0:
                    highlight.moveTo(point)
                else:
                    highlight.lineTo(point)
            painter.setPen(QPen(self._silver(int(88 + activity * 150 - layer * 15), 255), 1.0,
                                Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawPath(highlight)

            # Two faint internal refractions make the silver strip feel like
            # translucent glass instead of an opaque painted bar.
            for reflection in (-1, 1):
                inner = QPainterPath()
                for index, point in enumerate(centre):
                    if index == 0:
                        inner.moveTo(QPointF(point.x(), point.y() + reflection * radius * 0.045))
                    else:
                        inner.lineTo(QPointF(point.x(), point.y() + reflection * radius * 0.045))
                painter.setPen(QPen(self._silver(int(22 + activity * 48), 255), 0.55,
                                    Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawPath(inner)

    def _draw_glitch_fragments(self, painter: QPainter, cx: float, cy: float, radius: float, activity: float) -> None:
        """Add restrained monochrome scanline glitches like the reference clip."""
        intensity = activity * (0.35 + 0.65 * abs(math.sin(self._phase * 1.7)))
        if intensity < 0.12:
            return
        for index in range(7):
            phase = self._phase * (1.4 + index * 0.06) + index * 2.7
            y = cy + math.sin(phase) * radius * 0.30
            length = radius * (0.35 + 0.85 * abs(math.sin(phase * 1.3)))
            drift = math.sin(phase * 2.1) * radius * 0.28
            x1 = cx + drift - length
            x2 = cx + drift + length
            alpha = int(10 + intensity * 65 * (1.0 - index / 10.0))
            painter.setPen(QPen(self._silver(alpha, 238), 0.45 + (index % 3) * 0.35,
                                Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawLine(QPointF(x1, y), QPointF(x2, y + math.sin(phase) * 0.7))

    def _draw_particles(self, painter: QPainter, cx: float, cy: float, radius: float, activity: float) -> None:
        count = 28 if self._state == OrbState.WORKING else 18
        for index in range(count):
            angle = (index / count) * math.tau + math.radians(self._rotation * (0.35 + index % 3 * 0.08))
            orbit = radius + 12.0 + math.sin(self._phase * 1.4 + index) * (2.0 + activity * 5.0)
            x = cx + math.cos(angle) * orbit
            y = cy + math.sin(angle) * orbit * 0.82
            size = 0.8 + activity * (1.3 if index % 3 == 0 else 0.55)
            alpha = int(30 + activity * 180 * (0.45 + 0.55 * abs(math.sin(self._phase + index))))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(self._silver(alpha, 250)))
            painter.drawEllipse(QPointF(x, y), size, size)

    def _draw_core(self, painter: QPainter, cx: float, cy: float, radius: float) -> None:
        rect = QRectF(cx - radius, cy - radius, radius * 2.0, radius * 2.0)
        core = QRadialGradient(QPointF(cx - radius * 0.32, cy - radius * 0.38), radius * 1.12)
        core.setColorAt(0.0, QColor(78, 78, 78, 255))
        core.setColorAt(0.16, QColor(26, 26, 26, 255))
        core.setColorAt(0.72, QColor(3, 3, 3, 255))
        core.setColorAt(0.94, QColor(0, 0, 0, 255))
        core.setColorAt(1.0, QColor(170, 170, 170, 170))
        painter.setPen(QPen(self._silver(170, 205), 1.1))
        painter.setBrush(QBrush(core))
        painter.drawEllipse(rect)
        highlight = QRadialGradient(QPointF(cx - radius * 0.28, cy - radius * 0.42), radius * 0.58)
        highlight.setColorAt(0.0, QColor(255, 255, 255, 38))
        highlight.setColorAt(0.5, QColor(200, 200, 200, 10))
        highlight.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(highlight))
        painter.drawEllipse(rect)

    def _draw_status(self, painter: QPainter, cx: float, y: float) -> None:
        painter.save()
        font = QFont(Theme.FONT_FAMILY, 9)
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        painter.setPen(QColor(190, 190, 190, 220))
        painter.drawText(QRectF(cx - 170, y - 15, 340, 20), Qt.AlignmentFlag.AlignCenter, self._status_text)
        painter.restore()
