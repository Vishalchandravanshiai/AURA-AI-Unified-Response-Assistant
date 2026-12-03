"""Reusable, premium UI components for AURA AI inspired by Siri and modern desktop assistants."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Optional

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from aura.ui.theme import Theme


# ============================================================================
# 1. Custom Frameless Title Bar
# ============================================================================
class TitleBar(QWidget):
    """Custom sleek title bar with window controls and dragging support."""

    def __init__(self, parent_window: QWidget) -> None:
        super().__init__(parent_window)
        self._window = parent_window
        self._drag_position: Optional[QPoint] = None
        self.setFixedHeight(38)
        self.setStyleSheet(f"background-color: transparent;")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 12, 0)
        layout.setSpacing(8)

        # Title / Brand in titlebar
        self.title_label = QLabel("AURA AI — Intelligent Desktop Assistant")
        self.title_label.setStyleSheet(
            f"color: {Theme.TEXT_MUTED}; font-size: 11px; font-weight: 500;"
        )
        layout.addWidget(self.title_label)
        layout.addStretch()

        # Window Controls: Minimize, Maximize, Close
        btn_style = f"""
        QPushButton {{
            background: transparent;
            color: {Theme.TEXT_SECONDARY};
            border: none;
            border-radius: 4px;
            font-size: 12px;
            font-weight: bold;
            padding: 4px 10px;
        }}
        QPushButton:hover {{
            background: rgba(255, 255, 255, 0.08);
            color: {Theme.TEXT_PRIMARY};
        }}
        """

        self.min_btn = QPushButton("—")
        self.min_btn.setStyleSheet(btn_style)
        self.min_btn.clicked.connect(self._window.showMinimized)
        layout.addWidget(self.min_btn)

        self.max_btn = QPushButton("▢")
        self.max_btn.setStyleSheet(btn_style)
        self.max_btn.clicked.connect(self._toggle_maximize)
        layout.addWidget(self.max_btn)

        self.close_btn = QPushButton("✕")
        self.close_btn.setStyleSheet(f"""
        QPushButton {{
            background: transparent;
            color: {Theme.TEXT_SECONDARY};
            border: none;
            border-radius: 4px;
            font-size: 12px;
            padding: 4px 10px;
        }}
        QPushButton:hover {{
            background: {Theme.DANGER_RED};
            color: white;
        }}
        """)
        self.close_btn.clicked.connect(self._window.close)
        layout.addWidget(self.close_btn)

    def _toggle_maximize(self) -> None:
        if self._window.isMaximized():
            self._window.showNormal()
            self.max_btn.setText("▢")
        else:
            self._window.showMaximized()
            self.max_btn.setText("❐")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_position = event.globalPosition().toPoint() - self._window.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() == Qt.MouseButton.LeftButton and self._drag_position is not None:
            if not self._window.isMaximized():
                self._window.move(event.globalPosition().toPoint() - self._drag_position)
                event.accept()

    def mouseReleaseEvent(self, _event) -> None:
        self._drag_position = None


# ============================================================================
# 2. Mini Glowing Orb Icon (for brand header and avatar)
# ============================================================================
class MiniOrbIcon(QWidget):
    """Compact glowing orb icon for avatars and headers."""

    def __init__(self, size: int = 36, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._size = size
        self.setFixedSize(size, size)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy = self._size / 2.0, self._size / 2.0
        r = self._size * 0.42

        # Outer glow
        glow = QRadialGradient(QPointF(cx, cy), r * 1.3)
        glow.setColorAt(0.0, QColor(0, 242, 254, 130))
        glow.setColorAt(0.6, QColor(139, 92, 246, 80))
        glow.setColorAt(1.0, QColor(236, 72, 153, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(glow))
        painter.drawEllipse(QPointF(cx, cy), r * 1.3, r * 1.3)

        # Outer ring
        ring_pen = QPen(QColor(56, 189, 248, 220), 1.8)
        painter.setPen(ring_pen)
        painter.drawEllipse(QPointF(cx, cy), r, r)

        # Inner dark core
        core = QRadialGradient(QPointF(cx - r * 0.3, cy - r * 0.3), r * 0.8)
        core.setColorAt(0.0, QColor(20, 30, 55))
        core.setColorAt(1.0, QColor(8, 12, 24))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(core))
        painter.drawEllipse(QPointF(cx, cy), r * 0.82, r * 0.82)

        # Inner cyan dot
        dot = QRadialGradient(QPointF(cx, cy), r * 0.35)
        dot.setColorAt(0.0, QColor(0, 242, 254, 255))
        dot.setColorAt(1.0, QColor(139, 92, 246, 0))
        painter.setBrush(QBrush(dot))
        painter.drawEllipse(QPointF(cx, cy), r * 0.35, r * 0.35)


# ============================================================================
# 3. Sidebar Navigation Button
# ============================================================================
class SidebarNavButton(QPushButton):
    """Sleek navigation pill button with glowing active state."""

    def __init__(self, icon_text: str, label_text: str, active: bool = False, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.icon_text = icon_text
        self.label_text = label_text
        self._active = active
        self.setFixedHeight(44)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._update_style()

    def set_active(self, active: bool) -> None:
        self._active = active
        self._update_style()

    def _update_style(self) -> None:
        if self._active:
            self.setStyleSheet(f"""
            QPushButton {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #777777, stop:1 #d7d7d7);
                border: 1px solid rgba(147, 197, 253, 0.4);
                border-radius: 12px;
                color: #ffffff;
                font-weight: 600;
                font-size: 13px;
                text-align: left;
                padding-left: 14px;
            }}
            """)
        else:
            self.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                border: 1px solid transparent;
                border-radius: 12px;
                color: {Theme.TEXT_SECONDARY};
                font-weight: 500;
                font-size: 13px;
                text-align: left;
                padding-left: 14px;
            }}
            QPushButton:hover {{
                background: rgba(255, 255, 255, 0.05);
                color: {Theme.TEXT_PRIMARY};
            }}
            """)
        self.setText(f"  {self.icon_text}   {self.label_text}")


# ============================================================================
# 4. Quick Action Card (Hero Section)
# ============================================================================
class QuickActionCard(QFrame):
    """Rounded glassmorphic card with icon, title, description, and hover elevation."""

    clicked = Signal()

    def __init__(
        self,
        icon_symbol: str,
        title: str,
        description: str,
        accent_color: str = Theme.ELECTRIC_BLUE,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(72)
        self.setMinimumWidth(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.setStyleSheet(f"""
        QFrame {{
            background-color: {Theme.BG_CARD};
            border: 1px solid {Theme.GLASS_BORDER};
            border-radius: 14px;
        }}
        QFrame:hover {{
            background-color: {Theme.BG_CARD_HOVER};
            border: 1px solid {accent_color};
        }}
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(12)

        # Icon badge
        icon_badge = QLabel(icon_symbol)
        icon_badge.setFixedSize(36, 36)
        icon_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_badge.setStyleSheet(f"""
        background-color: rgba(255, 255, 255, 0.06);
        border: 1px solid {Theme.GLASS_BORDER};
        border-radius: 10px;
        font-size: 17px;
        color: {accent_color};
        """)
        layout.addWidget(icon_badge)

        # Text labels
        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(2)

        title_lbl = QLabel(title)
        title_lbl.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; font-size: 12px; font-weight: 600; border: none; background: transparent;")
        desc_lbl = QLabel(description)
        desc_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 10px; border: none; background: transparent;")

        text_layout.addWidget(title_lbl)
        text_layout.addWidget(desc_lbl)
        layout.addLayout(text_layout)
        layout.addStretch()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


# ============================================================================
# 5. Suggested Prompt Pill
# ============================================================================
class SuggestedPromptPill(QPushButton):
    """Pill button above the bottom voice dock for 1-click execution."""

    def __init__(self, icon_str: str, text: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(f"{icon_str}  {text}", parent)
        self.prompt_text = text
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(f"""
        QPushButton {{
            background-color: rgba(18, 25, 45, 0.7);
            border: 1px solid {Theme.GLASS_BORDER};
            border-radius: 17px;
            color: {Theme.TEXT_SECONDARY};
            font-size: 11px;
            font-weight: 500;
            padding: 0px 10px;
        }}
        QPushButton:hover {{
            background-color: {Theme.BG_CARD_HOVER};
            border: 1px solid rgba(56, 189, 248, 0.4);
            color: {Theme.TEXT_PRIMARY};
        }}
        QPushButton:pressed {{
            background-color: {Theme.BG_PANEL};
        }}
        """)


# ============================================================================
# 6. Live Activity Checklist Card (Inside Assistant Message)
# ============================================================================
class ActivityChecklistCard(QFrame):
    """Dynamic live execution checklist displaying real backend events."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setStyleSheet(f"""
        QFrame {{
            background-color: {Theme.BG_INSET};
            border: 1px solid rgba(255, 255, 255, 0.06);
            border-radius: 10px;
        }}
        """)
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(14, 12, 14, 12)
        self.layout.setSpacing(8)
        self._items: list[QLabel] = []

    def add_step(self, text: str, status: str = "in_progress") -> QLabel:
        """Add an execution step row."""
        lbl = QLabel()
        lbl.setStyleSheet(f"border: none; background: transparent; font-size: 12px;")
        self.update_step_label(lbl, text, status)
        self.layout.addWidget(lbl)
        self._items.append(lbl)
        return lbl

    @staticmethod
    def update_step_label(lbl: QLabel, text: str, status: str) -> None:
        if status == "success" or status == "done":
            lbl.setText(f"✓  {text}")
            lbl.setStyleSheet(f"color: {Theme.SUCCESS_TEXT}; font-size: 12px; font-weight: 500; border: none; background: transparent;")
        elif status == "failed" or status == "error":
            lbl.setText(f"✕  {text}")
            lbl.setStyleSheet(f"color: {Theme.DANGER_RED}; font-size: 12px; font-weight: 500; border: none; background: transparent;")
        elif status == "blocked":
            lbl.setText(f"⚠  {text}")
            lbl.setStyleSheet(f"color: {Theme.WARNING_AMBER}; font-size: 12px; border: none; background: transparent;")
        elif status == "unverified":
            lbl.setText(f"◔  {text}")
            lbl.setStyleSheet(f"color: {Theme.WARNING_AMBER}; font-size: 12px; border: none; background: transparent;")
        else:
            # In progress
            lbl.setText(f"◌  {text}")
            lbl.setStyleSheet(f"color: {Theme.ELECTRIC_BLUE}; font-size: 12px; border: none; background: transparent;")


# ============================================================================
# 7. Chat Message Bubble (User & Assistant)
# ============================================================================
class ChatMessageWidget(QWidget):
    """Complete chat message bubble supporting user & assistant with live checklist."""

    def __init__(
        self,
        role: str,
        content: str,
        timestamp: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.role = role
        self.timestamp = timestamp or datetime.now().strftime("%I:%M %p")
        self.checklist_card: Optional[ActivityChecklistCard] = None

        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(12, 6, 12, 6)
        main_layout.setSpacing(10)

        if role == "user":
            main_layout.addStretch()

            # Bubble container
            bubble_col = QVBoxLayout()
            bubble_col.setSpacing(4)
            bubble_col.setAlignment(Qt.AlignmentFlag.AlignRight)

            bubble = QFrame()
            bubble.setStyleSheet(f"""
            QFrame {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #303030, stop:1 #555555);
                border: 1px solid rgba(96, 165, 250, 0.3);
                border-radius: 16px;
                border-top-right-radius: 4px;
            }}
            """)
            b_layout = QVBoxLayout(bubble)
            b_layout.setContentsMargins(16, 12, 16, 12)

            self.text_label = QLabel(content)
            self.text_label.setWordWrap(True)
            self.text_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.text_label.setStyleSheet("color: #ffffff; font-size: 13px; font-weight: 500; border: none; background: transparent;")
            b_layout.addWidget(self.text_label)

            bubble_col.addWidget(bubble)

            # Timestamp & user avatar
            meta_layout = QHBoxLayout()
            meta_layout.setContentsMargins(0, 0, 4, 0)
            meta_layout.addStretch()

            time_lbl = QLabel(self.timestamp)
            time_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 11px;")
            meta_layout.addWidget(time_lbl)

            user_icon = QLabel("👤")
            user_icon.setStyleSheet(f"color: {Theme.TEXT_SECONDARY}; font-size: 12px; margin-left: 4px;")
            meta_layout.addWidget(user_icon)

            bubble_col.addLayout(meta_layout)
            main_layout.addLayout(bubble_col)

        else:
            # Assistant Message
            avatar = MiniOrbIcon(size=32)
            main_layout.addWidget(avatar, alignment=Qt.AlignmentFlag.AlignTop)

            bubble_col = QVBoxLayout()
            bubble_col.setSpacing(6)
            bubble_col.setAlignment(Qt.AlignmentFlag.AlignLeft)

            self.bubble = QFrame()
            self.bubble.setStyleSheet(f"""
            QFrame {{
                background-color: {Theme.ASSISTANT_BUBBLE};
                border: 1px solid {Theme.ASSISTANT_BUBBLE_BORDER};
                border-radius: 16px;
                border-top-left-radius: 4px;
            }}
            """)
            self.b_layout = QVBoxLayout(self.bubble)
            self.b_layout.setContentsMargins(16, 14, 16, 14)
            self.b_layout.setSpacing(10)

            self.text_label = QLabel(content)
            self.text_label.setWordWrap(True)
            self.text_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.text_label.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; font-size: 13px; line-height: 1.4; border: none; background: transparent;")
            self.b_layout.addWidget(self.text_label)

            bubble_col.addWidget(self.bubble)

            # Footer: Timestamp & Reaction Buttons (thumbs up, thumbs down, copy)
            meta_layout = QHBoxLayout()
            meta_layout.setContentsMargins(4, 0, 0, 0)
            meta_layout.setSpacing(8)

            time_lbl = QLabel(self.timestamp)
            time_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 11px;")
            meta_layout.addWidget(time_lbl)

            btn_react_style = f"""
            QPushButton {{
                background: transparent;
                border: none;
                color: {Theme.TEXT_MUTED};
                font-size: 12px;
                padding: 2px 4px;
            }}
            QPushButton:hover {{
                color: {Theme.TEXT_PRIMARY};
            }}
            """
            like_btn = QPushButton("👍")
            like_btn.setStyleSheet(btn_react_style)
            dislike_btn = QPushButton("👎")
            dislike_btn.setStyleSheet(btn_react_style)
            copy_btn = QPushButton("📋")
            copy_btn.setStyleSheet(btn_react_style)
            copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.text_label.text()))

            meta_layout.addWidget(like_btn)
            meta_layout.addWidget(dislike_btn)
            meta_layout.addWidget(copy_btn)
            meta_layout.addStretch()

            bubble_col.addLayout(meta_layout)
            main_layout.addLayout(bubble_col)
            main_layout.addStretch()

    def ensure_checklist(self) -> ActivityChecklistCard:
        """Create or return the embedded checklist box inside the assistant bubble."""
        if self.checklist_card is None:
            self.checklist_card = ActivityChecklistCard()
            self.b_layout.insertWidget(1, self.checklist_card)
        return self.checklist_card

    def set_content(self, text: str) -> None:
        self.text_label.setText(text)

    def set_outcome(self, text: str) -> None:
        """Set the final outcome text displayed below the activity checklist."""
        if not hasattr(self, "outcome_label") or self.outcome_label is None:
            self.outcome_label = QLabel(text)
            self.outcome_label.setWordWrap(True)
            self.outcome_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.outcome_label.setStyleSheet(
                f"color: {Theme.TEXT_PRIMARY}; font-size: 13px; font-weight: 500; border: none; background: transparent; margin-top: 4px;"
            )
            self.b_layout.addWidget(self.outcome_label)
        else:
            self.outcome_label.setText(text)


# ============================================================================
# 8. Tool Directory Item (Right Sidebar)
# ============================================================================
class ToolDirectoryItem(QFrame):
    """Right-sidebar tool card displaying tool title, description, and chevron."""

    clicked = Signal(str)

    def __init__(
        self,
        icon_str: str,
        name: str,
        description: str,
        tool_id: str,
        accent_color: str = Theme.ELECTRIC_BLUE,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.tool_id = tool_id
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(58)
        self.setStyleSheet(f"""
        QFrame {{
            background-color: {Theme.BG_CARD};
            border: 1px solid {Theme.GLASS_BORDER};
            border-radius: 12px;
        }}
        QFrame:hover {{
            background-color: {Theme.BG_CARD_HOVER};
            border: 1px solid rgba(56, 189, 248, 0.4);
        }}
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 12, 8)
        layout.setSpacing(10)

        # Icon box
        icon_box = QLabel(icon_str)
        icon_box.setFixedSize(32, 32)
        icon_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_box.setStyleSheet(f"""
        background-color: rgba(255, 255, 255, 0.05);
        border-radius: 8px;
        font-size: 15px;
        color: {accent_color};
        """)
        layout.addWidget(icon_box)

        # Labels
        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)

        name_lbl = QLabel(name)
        name_lbl.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; font-size: 12px; font-weight: 600; border: none; background: transparent;")
        desc_lbl = QLabel(description)
        desc_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 10px; border: none; background: transparent;")

        text_col.addWidget(name_lbl)
        text_col.addWidget(desc_lbl)
        layout.addLayout(text_col)
        layout.addStretch()

        chevron = QLabel("›")
        chevron.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 16px; font-weight: bold; border: none; background: transparent;")
        layout.addWidget(chevron)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.tool_id)
        super().mousePressEvent(event)


# ============================================================================
# 9. Recent Action Item (Right Sidebar)
# ============================================================================
class RecentActionItem(QFrame):
    """Right-sidebar row representing a completed action."""

    def __init__(
        self,
        title: str,
        timestamp: Optional[str] = None,
        success: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        time_str = timestamp or datetime.now().strftime("%I:%M %p")
        self.setFixedHeight(36)
        self.setStyleSheet(f"""
        QFrame {{
            background: transparent;
            border-bottom: 1px solid rgba(255, 255, 255, 0.04);
        }}
        """)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(8)

        status_icon = QLabel("✓" if success else "✕")
        status_color = Theme.SUCCESS_GREEN if success else Theme.DANGER_RED
        status_icon.setStyleSheet(f"color: {status_color}; font-size: 12px; font-weight: bold; border: none;")
        layout.addWidget(status_icon)

        title_lbl = QLabel(title)
        title_lbl.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; font-size: 12px; border: none;")
        layout.addWidget(title_lbl)
        layout.addStretch()

        time_lbl = QLabel(time_str)
        time_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 11px; border: none;")
        layout.addWidget(time_lbl)
