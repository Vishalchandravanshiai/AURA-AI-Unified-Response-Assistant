"""Main application window for AURA AI desktop assistant."""

from __future__ import annotations

from datetime import datetime
import logging
import re
import time
from typing import Any, Optional

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Slot
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QRadialGradient
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QComboBox,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
    QMessageBox,
)

from aura.agent import Agent
from aura.config import Settings
from aura.providers import Message
from aura.speech import ResponseDelivery, SpeechQueue, SpeechRecognizer
from aura.ui.components import (
    ActivityChecklistCard,
    ChatMessageWidget,
    MiniOrbIcon,
    QuickActionCard,
    RecentActionItem,
    SidebarNavButton,
    SuggestedPromptPill,
    TitleBar,
    ToolDirectoryItem,
)
from aura.ui.orb import LivingOrbWidget, OrbState
from aura.ui.theme import Theme
from aura.ui.worker import AgentWorker, VoiceWorker

logger = logging.getLogger(__name__)


class AuraMainWindow(QMainWindow):
    """The central AURA AI desktop application window."""

    # Keep the assistant available for natural greetings while retaining a
    # short, reliable trigger that works well with local Whisper transcripts.
    WAKE_WORD_PATTERN = re.compile(
        r"\b(?:(?:hello|hey|hi|okay|ok)\s+)?(?:aura(?:\s+ai)?|ora|jarvis)\b",
        re.IGNORECASE,
    )

    def __init__(
        self,
        agent: Agent,
        settings: Settings,
        speech_recognizer: Optional[SpeechRecognizer] = None,
        speech_queue: Optional[SpeechQueue] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.agent = agent
        self.settings = settings
        self.speech_recognizer = speech_recognizer
        self.speech_queue = speech_queue or SpeechQueue(on_error=lambda err: logger.error("Speech error: %s", err))
        self.response_delivery = ResponseDelivery(
            lambda: self.speech_queue,
            on_delivery_failure=lambda err: logger.error("Response delivery failed: %s", err),
        )

        # Application state
        self.history: list[Message] = []
        # Kept for compatibility with existing UI callers; response delivery is
        # intentionally always enabled.
        self.speech_enabled: bool = True
        self.voice_mode_active: bool = False
        self._current_agent_worker: Optional[AgentWorker] = None
        self._current_voice_worker: Optional[VoiceWorker] = None
        self._active_assistant_widget: Optional[ChatMessageWidget] = None
        self._active_checklist: Optional[ActivityChecklistCard] = None
        self._step_labels: list[QLabel] = []
        self._speech_monitor_generation = 0
        self._shown_speech_error: Exception | None = None
        self._provider_switch: QComboBox | None = None
        self._voice_capture_requested = False
        self._voice_restart_delay_ms = 150
        self._voice_follow_up_until = 0.0

        # Window properties
        self.setWindowTitle("AURA AI — Your Local AI Assistant")
        self.resize(1280, 820)
        self.setMinimumSize(1040, 680)

        # Build UI layout
        self._init_ui()

    def _init_ui(self) -> None:
        # Root central container
        central_widget = QWidget(self)
        central_widget.setStyleSheet(f"background-color: {Theme.BG_WINDOW};")
        self.setCentralWidget(central_widget)

        root_layout = QVBoxLayout(central_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # 1. Custom Title Bar
        self.title_bar = TitleBar(self)
        root_layout.addWidget(self.title_bar)

        # 2. Main 3-Column Content Body
        body_layout = QHBoxLayout()
        body_layout.setContentsMargins(14, 0, 14, 14)
        body_layout.setSpacing(12)

        # --- A. Left Sidebar ---
        self.left_sidebar = self._build_left_sidebar()
        body_layout.addWidget(self.left_sidebar)

        # --- B. Center Workspace ---
        self.center_workspace = self._build_center_workspace()
        body_layout.addWidget(self.center_workspace, stretch=1)

        # --- C. Right Sidebar ---
        self.right_sidebar = self._build_right_sidebar()
        body_layout.addWidget(self.right_sidebar)

        root_layout.addLayout(body_layout)

    # ========================================================================
    # Left Sidebar Implementation
    # ========================================================================
    def _build_left_sidebar(self) -> QWidget:
        sidebar = QFrame()
        sidebar.setFixedWidth(200)
        sidebar.setStyleSheet(f"""
        QFrame {{
            background-color: {Theme.BG_PANEL};
            border: 1px solid {Theme.GLASS_BORDER};
            border-radius: 16px;
        }}
        """)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(12, 16, 12, 16)
        layout.setSpacing(10)

        # Brand header: Glowing Orb Icon + Title + Subtitle
        brand_layout = QHBoxLayout()
        brand_layout.setSpacing(10)

        brand_icon = MiniOrbIcon(size=36)
        brand_layout.addWidget(brand_icon)

        brand_text_col = QVBoxLayout()
        brand_text_col.setSpacing(1)
        brand_title = QLabel("AURA AI")
        brand_title.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; font-size: 15px; font-weight: 700; border: none; background: transparent;")
        brand_sub = QLabel("Your Local AI Assistant")
        brand_sub.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 10px; border: none; background: transparent;")
        brand_text_col.addWidget(brand_title)
        brand_text_col.addWidget(brand_sub)
        brand_layout.addLayout(brand_text_col)

        layout.addLayout(brand_layout)
        layout.addSpacing(14)

        # Navigation menu buttons
        self.nav_buttons: list[SidebarNavButton] = []

        btn_chat = SidebarNavButton("💬", "Chat", active=True)
        btn_chat.clicked.connect(lambda: self._set_active_nav(0))
        layout.addWidget(btn_chat)
        self.nav_buttons.append(btn_chat)

        btn_voice = SidebarNavButton("🎙️", "Voice Mode", active=False)
        btn_voice.clicked.connect(self._toggle_voice_mode)
        layout.addWidget(btn_voice)
        self.nav_buttons.append(btn_voice)

        btn_desktop = SidebarNavButton("🖥️", "Desktop Control", active=False)
        btn_desktop.clicked.connect(lambda: self._populate_prompt("Open Notepad and write Hello from AURA AI."))
        layout.addWidget(btn_desktop)
        self.nav_buttons.append(btn_desktop)

        btn_apps = SidebarNavButton("⊞", "Apps && Web", active=False)
        btn_apps.clicked.connect(lambda: self._populate_prompt("Open YouTube and search for AI and machine learning tutorials."))
        layout.addWidget(btn_apps)
        self.nav_buttons.append(btn_apps)

        btn_settings = SidebarNavButton("⚙️", "Settings", active=False)
        btn_settings.clicked.connect(self._show_settings_dialog)
        layout.addWidget(btn_settings)
        self.nav_buttons.append(btn_settings)

        btn_history = SidebarNavButton("🕒", "History", active=False)
        btn_history.clicked.connect(self._clear_history)
        layout.addWidget(btn_history)
        self.nav_buttons.append(btn_history)

        layout.addStretch()

        # Bottom Provider & Cloud Status Badges
        status_box = QFrame()
        status_box.setStyleSheet(f"""
        QFrame {{
            background-color: {Theme.BG_INSET};
            border: 1px solid rgba(255, 255, 255, 0.05);
            border-radius: 12px;
            padding: 8px;
        }}
        """)
        s_layout = QVBoxLayout(status_box)
        s_layout.setContentsMargins(10, 8, 10, 8)
        s_layout.setSpacing(6)

        # Provider Status (Local Mode / Ollama)
        prov_row = QHBoxLayout()
        prov_row.setSpacing(6)
        dot_color = Theme.SUCCESS_GREEN if self.settings.provider in {"ollama", "auto"} else Theme.ELECTRIC_BLUE
        prov_dot = QLabel("◉")
        prov_dot.setStyleSheet(f"color: {dot_color}; font-size: 11px; border: none; background: transparent;")
        prov_row.addWidget(prov_dot)

        prov_col = QVBoxLayout()
        prov_col.setSpacing(1)
        prov_mode = "Local Mode" if self.settings.provider in {"ollama", "auto"} else "Cloud Mode"
        prov_lbl = QLabel(prov_mode)
        self._provider_label = prov_lbl
        prov_lbl.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; font-size: 11px; font-weight: 600; border: none; background: transparent;")
        
        model_display = self.settings.ollama_model if self.settings.provider in {"ollama", "auto"} else self.settings.gemini_model
        if "qwen" in model_display.lower():
            model_display = "Ollama • Qwen3 4B"
        sub_lbl = QLabel(model_display)
        self._provider_model_label = sub_lbl
        sub_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 9px; border: none; background: transparent;")

        prov_col.addWidget(prov_lbl)
        prov_col.addWidget(sub_lbl)
        prov_row.addLayout(prov_col)
        prov_row.addStretch()
        s_layout.addLayout(prov_row)

        # Runtime brain selector.  The agent and its desktop tools stay the same;
        # only the model provider changes.
        self._provider_switch = QComboBox()
        self._provider_switch.addItem("Local AI (Ollama)", "ollama")
        self._provider_switch.addItem("Cloud AI (Gemini)", "gemini")
        current = "gemini" if self.settings.provider == "gemini" else "ollama"
        self._provider_switch.setCurrentIndex(self._provider_switch.findData(current))
        self._provider_switch.setToolTip("Choose whether AURA thinks locally or through Gemini")
        self._provider_switch.currentIndexChanged.connect(self._switch_provider)
        s_layout.addWidget(self._provider_switch)

        # Cloud Access Badge
        cloud_row = QHBoxLayout()
        cloud_row.setSpacing(6)
        cloud_dot = QLabel("○" if not self.settings.allow_cloud else "●")
        cloud_dot.setStyleSheet(f"color: {Theme.TEXT_MUTED if not self.settings.allow_cloud else Theme.ELECTRIC_BLUE}; font-size: 11px; border: none; background: transparent;")
        cloud_row.addWidget(cloud_dot)

        cloud_text = "Cloud Access Disabled" if not self.settings.allow_cloud else "Cloud Access Enabled"
        cloud_lbl = QLabel(cloud_text)
        cloud_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 10px; border: none; background: transparent;")
        cloud_row.addWidget(cloud_lbl)
        cloud_row.addStretch()
        s_layout.addLayout(cloud_row)

        layout.addWidget(status_box)

        return sidebar

    @Slot(int)
    def _switch_provider(self, _index: int) -> None:
        """Switch brains safely; no silent fallback between local and cloud."""
        if self._provider_switch is None:
            return
        target = str(self._provider_switch.currentData())
        if target == ("gemini" if self.settings.provider == "gemini" else "ollama"):
            return
        from aura.providers import ProviderError, create_provider

        previous = self.settings.provider
        try:
            if target == "gemini":
                if not self.settings.allow_cloud:
                    answer = QMessageBox.question(
                        self, "Enable Cloud AI?",
                        "Gemini sends prompts to Google. Enable cloud mode for this session?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No,
                    )
                    if answer != QMessageBox.StandardButton.Yes:
                        raise ProviderError("Cloud mode was not enabled.")
                object.__setattr__(self.settings, "allow_cloud", True)
            else:
                object.__setattr__(self.settings, "allow_cloud", False)
            object.__setattr__(self.settings, "provider", target)
            self.agent.set_provider(create_provider(self.settings))
            Settings.save_provider(target, self.settings.allow_cloud)
            self._refresh_provider_badge()
        except Exception as exc:
            object.__setattr__(self.settings, "provider", previous)
            self._provider_switch.blockSignals(True)
            self._provider_switch.setCurrentIndex(self._provider_switch.findData("gemini" if previous == "gemini" else "ollama"))
            self._provider_switch.blockSignals(False)
            QMessageBox.warning(self, "Brain switch unavailable", str(exc))

    def _refresh_provider_badge(self) -> None:
        """Refresh sidebar labels after a runtime provider change."""
        if not hasattr(self, "_provider_label"):
            return
        local = self.settings.provider != "gemini"
        self._provider_label.setText("Local Mode" if local else "Cloud Mode")
        model = self.settings.ollama_model if local else self.settings.gemini_model
        self._provider_model_label.setText("Ollama • Qwen3 4B" if "qwen" in model.lower() else model)

    def _set_active_nav(self, index: int) -> None:
        for i, btn in enumerate(self.nav_buttons):
            btn.set_active(i == index)

    # ========================================================================
    # Center Workspace Implementation
    # ========================================================================
    def _build_center_workspace(self) -> QWidget:
        workspace = QFrame()
        workspace.setStyleSheet(f"""
        QFrame {{
            background-color: {Theme.BG_PANEL};
            border: 1px solid {Theme.GLASS_BORDER};
            border-radius: 16px;
        }}
        """)
        layout = QVBoxLayout(workspace)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(12)

        # 1. Hero Greeting Banner
        hero_layout = QVBoxLayout()
        hero_layout.setSpacing(4)
        hero_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        hero_title = QLabel(f"Hello, I'm <span style='color: {Theme.SILVER_BRIGHT}; font-weight: 800;'>AURA</span>")
        hero_title.setTextFormat(Qt.TextFormat.RichText)
        hero_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_title.setStyleSheet(f"font-size: 26px; font-weight: 700; color: {Theme.TEXT_PRIMARY}; border: none; background: transparent;")

        hero_sub = QLabel("Talk naturally. I can understand, think, and work on your computer.")
        hero_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_sub.setStyleSheet(f"font-size: 12px; color: {Theme.TEXT_MUTED}; border: none; background: transparent;")

        hero_layout.addWidget(hero_title)
        hero_layout.addWidget(hero_sub)
        layout.addLayout(hero_layout)

        # 2. Quick-Action Cards Row (4 Cards)
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)

        card_open_apps = QuickActionCard(
            "🖥️", "Open Apps", "Like Notepad, Chrome, etc.", accent_color=Theme.ELECTRIC_BLUE
        )
        card_open_apps.clicked.connect(lambda: self.submit_request("Open Notepad"))
        cards_layout.addWidget(card_open_apps)

        card_web = QuickActionCard(
            "🌐", "Search the Web", "YouTube, Gmail, etc.", accent_color=Theme.CYBER_VIOLET
        )
        card_web.clicked.connect(lambda: self.submit_request("Open YouTube and search for AI and machine learning tutorials."))
        cards_layout.addWidget(card_web)

        card_desktop = QuickActionCard(
            "⚙️", "Control Desktop", "Click, Type, Automate", accent_color=Theme.SUCCESS_GREEN
        )
        card_desktop.clicked.connect(lambda: self.submit_request("Open Notepad and write Hello from AURA AI."))
        cards_layout.addWidget(card_desktop)

        card_convo = QuickActionCard(
            "💬", "Have a Conversation", "Voice or Text", accent_color=Theme.WARNING_AMBER
        )
        card_convo.clicked.connect(lambda: self.submit_request("What can you do on my computer?"))
        cards_layout.addWidget(card_convo)

        layout.addLayout(cards_layout)

        # 3. Scrollable Conversation History
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setStyleSheet("background: transparent; border: none;")

        self.chat_container = QWidget()
        self.chat_container.setStyleSheet("background: transparent;")
        self.chat_layout = QVBoxLayout(self.chat_container)
        self.chat_layout.setContentsMargins(0, 8, 0, 8)
        self.chat_layout.setSpacing(10)
        self.chat_layout.addStretch()

        self.scroll_area.setWidget(self.chat_container)
        layout.addWidget(self.scroll_area, stretch=1)

        # 4. Suggested Prompts Row
        prompts_layout = QHBoxLayout()
        prompts_layout.setSpacing(8)

        p1 = SuggestedPromptPill("▶", "Open YouTube and search for AI/ML videos")
        p1.clicked.connect(lambda: self.submit_request("Open YouTube and search for AI/ML videos"))
        prompts_layout.addWidget(p1)

        p2 = SuggestedPromptPill("✉", "Open Gmail and compose an email")
        p2.clicked.connect(lambda: self.submit_request("Open Gmail"))
        prompts_layout.addWidget(p2)

        p3 = SuggestedPromptPill("📷", "Take a screenshot")
        p3.clicked.connect(lambda: self.submit_request("Observe the screen"))
        prompts_layout.addWidget(p3)

        p4 = SuggestedPromptPill("💡", "What can you do?")
        p4.clicked.connect(lambda: self.submit_request("What can you do?"))
        prompts_layout.addWidget(p4)

        layout.addLayout(prompts_layout)

        # 5. Bottom Voice-Control Dock (Living Orb Centerpiece)
        voice_dock = QFrame()
        voice_dock.setStyleSheet(f"""
        QFrame {{
            background-color: {Theme.BG_INSET};
            border: 1px solid rgba(255, 255, 255, 0.06);
            border-radius: 16px;
        }}
        """)
        dock_layout = QHBoxLayout(voice_dock)
        dock_layout.setContentsMargins(14, 6, 14, 6)
        dock_layout.setSpacing(12)

        dock_layout.addStretch()

        # The Living Voice Orb (Center)
        self.living_orb = LivingOrbWidget()
        self.living_orb.clicked.connect(self._on_orb_clicked)
        dock_layout.addWidget(self.living_orb)

        dock_layout.addStretch()

        layout.addWidget(voice_dock)

        # 6. Text Input Composer Bar
        composer_layout = QHBoxLayout()
        composer_layout.setSpacing(8)

        self.input_field = QLineEdit()
        self.input_field.setPlaceholderText("Ask AURA to do anything on your computer...")
        self.input_field.returnPressed.connect(self._on_send_clicked)
        composer_layout.addWidget(self.input_field, stretch=1)

        self.send_btn = QPushButton("➤")
        self.send_btn.setFixedSize(42, 42)
        self.send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_btn.setStyleSheet(f"""
        QPushButton {{
            background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #777777, stop:1 #d7d7d7);
            border: 1px solid rgba(96, 165, 250, 0.4);
            border-radius: 12px;
            color: white;
            font-size: 15px;
            font-weight: bold;
        }}
        QPushButton:hover {{
            background: #eeeeee;
            color: #111111;
        }}
        """)
        self.send_btn.clicked.connect(self._on_send_clicked)
        composer_layout.addWidget(self.send_btn)

        layout.addLayout(composer_layout)

        return workspace

    # ========================================================================
    # Right Sidebar Implementation
    # ========================================================================
    def _build_right_sidebar(self) -> QWidget:
        sidebar = QFrame()
        sidebar.setFixedWidth(240)
        sidebar.setStyleSheet(f"""
        QFrame {{
            background-color: {Theme.BG_PANEL};
            border: 1px solid {Theme.GLASS_BORDER};
            border-radius: 16px;
        }}
        """)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 16, 14, 16)
        layout.setSpacing(12)

        # Tools Section Header
        tools_header = QHBoxLayout()
        tools_title = QLabel("Tools")
        tools_title.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; font-size: 13px; font-weight: 700; border: none; background: transparent;")
        view_all_lbl = QLabel("View All")
        view_all_lbl.setStyleSheet(f"color: {Theme.ELECTRIC_BLUE}; font-size: 11px; border: none; background: transparent;")
        tools_header.addWidget(tools_title)
        tools_header.addStretch()
        tools_header.addWidget(view_all_lbl)
        layout.addLayout(tools_header)

        # Tool Items (5 interactive tools)
        t1 = ToolDirectoryItem("🖥️", "Open Application", "Notepad, Calculator, etc.", "open_app", accent_color=Theme.ELECTRIC_BLUE)
        t1.clicked.connect(lambda: self._populate_prompt("Open Notepad"))
        layout.addWidget(t1)

        t2 = ToolDirectoryItem("🌐", "Open URL", "YouTube, Gmail, etc.", "open_url", accent_color=Theme.CYBER_VIOLET)
        t2.clicked.connect(lambda: self._populate_prompt("Open YouTube"))
        layout.addWidget(t2)

        t3 = ToolDirectoryItem("⌨️", "Type Text", "Type in any window", "type_text", accent_color=Theme.NEON_CYAN)
        t3.clicked.connect(lambda: self._populate_prompt("Write Hello from AURA AI in Notepad"))
        layout.addWidget(t3)

        t4 = ToolDirectoryItem("🖱️", "Mouse & Keyboard", "Click, press keys, navigate", "mouse_keys", accent_color=Theme.WARNING_AMBER)
        t4.clicked.connect(lambda: self._populate_prompt("Press the enter key"))
        layout.addWidget(t4)

        t5 = ToolDirectoryItem("📷", "Take Screenshot", "With your permission", "screenshot", accent_color=Theme.ACCENT_BLUE)
        t5.clicked.connect(lambda: self._populate_prompt("Observe the screen"))
        layout.addWidget(t5)

        layout.addSpacing(8)

        # Recent Actions Section Header
        recent_header = QHBoxLayout()
        recent_title = QLabel("Recent Actions")
        recent_title.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; font-size: 13px; font-weight: 700; border: none; background: transparent;")
        clear_lbl = QLabel("Clear")
        clear_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_lbl.setStyleSheet(f"color: {Theme.TEXT_MUTED}; font-size: 11px; border: none; background: transparent;")
        clear_lbl.mousePressEvent = lambda _e: self._clear_recent_actions()
        recent_header.addWidget(recent_title)
        recent_header.addStretch()
        recent_header.addWidget(clear_lbl)
        layout.addLayout(recent_header)

        # Recent Actions List container
        self.recent_actions_container = QVBoxLayout()
        self.recent_actions_container.setSpacing(4)
        layout.addLayout(self.recent_actions_container)

        # Initial demo items matching the screenshot
        self.add_recent_action("Opened Notepad", success=True, time_str="11:24 AM")
        self.add_recent_action("Typed 20 characters", success=True, time_str="11:24 AM")
        self.add_recent_action("Opened YouTube", success=True, time_str="11:18 AM")
        self.add_recent_action("Opened Gmail", success=True, time_str="11:15 AM")

        layout.addStretch()

        return sidebar

    # ========================================================================
    # Chat & Agent Workflow Integration
    # ========================================================================
    def _populate_prompt(self, text: str) -> None:
        self.input_field.setText(text)
        self.input_field.setFocus()

    def _on_send_clicked(self) -> None:
        text = self.input_field.text().strip()
        if not text:
            return
        self.input_field.clear()
        self.submit_request(text)

    def submit_request(self, user_prompt: str) -> None:
        """Submit a prompt to the backend agent with live checklist and state updates."""
        if not user_prompt.strip():
            return

        # 1. Add User message to UI and history
        self.add_user_message(user_prompt)
        self.history.append(Message("user", user_prompt))

        # 2. Add Assistant placeholder with live activity checklist
        initial_ack = "I’m working on that now."

        self._active_assistant_widget = self.add_assistant_message(initial_ack)
        self._active_checklist = self._active_assistant_widget.ensure_checklist()
        self._step_labels.clear()

        # 3. Animate Orb to THINKING
        self.living_orb.set_state(OrbState.THINKING, status_text="Thinking...")

        # Acknowledgements are responses too, so they use the same mandatory
        # delivery layer as the final answer.
        self.response_delivery.deliver(initial_ack, lambda _message: None)

        # 5. Launch AgentWorker
        self._current_agent_worker = AgentWorker(self.agent, self.history)
        self._current_agent_worker.step_started.connect(self._on_agent_step_started)
        self._current_agent_worker.step_result.connect(self._on_agent_step_result)
        self._current_agent_worker.agent_finished.connect(self._on_agent_finished)
        self._current_agent_worker.agent_error.connect(self._on_agent_error)
        self._current_agent_worker.start()

    @Slot(str, dict)
    def _on_agent_step_started(self, name: str, args: dict[str, Any]) -> None:
        """Called immediately before a tool runs."""
        display_names = {
            "open_application": f"Opening {args.get('application', 'application')}...",
            "open_url": f"Opening {args.get('url', 'website')}...",
            "search_youtube": f"Searching YouTube for \"{args.get('query', '')}\"...",
            "open_gmail": "Opening Gmail in browser...",
            "type_text": f"Typing: \"{args.get('text', '')}\"",
            "mouse_click": f"Clicking at ({args.get('x', 0)}, {args.get('y', 0)})...",
            "press_key": f"Pressing key: {args.get('key', '')}...",
            "wait": f"Waiting {args.get('seconds', 1)}s for load...",
            "observe_screen": "Observing the screen...",
        }
        step_text = display_names.get(name, f"Performing {name.replace('_', ' ')}...")

        # Animate Living Orb to WORKING
        self.living_orb.set_state(OrbState.WORKING, status_text=step_text, task_name=name)

        # Add current in-progress item to live checklist
        if self._active_checklist is not None:
            lbl = self._active_checklist.add_step(step_text, status="in_progress")
            self._step_labels.append(lbl)
            self._scroll_to_bottom()

        self.response_delivery.deliver(step_text, lambda _message: None)

    @Slot(str, dict, dict)
    def _on_agent_step_result(self, name: str, args: dict[str, Any], result: dict[str, Any]) -> None:
        descriptions = {
            "open_application": f"Opened {args.get('application', 'application')}",
            "type_text": f"Typed {len(args.get('text', ''))} characters",
            "search_youtube": "Opened YouTube search URL",
            "open_url": "Opened website URL",
            "open_gmail": "Opened Gmail URL",
            "observe_screen": "Captured screen",
            "mouse_click": "Sent mouse click",
            "press_key": f"Pressed {args.get('key', 'key')}",
        }
        label_text = descriptions.get(name, name.replace("_", " ").title())
        if result.get("verified"):
            status = "success"
        elif result.get("needs_user_action"):
            status = "blocked"
        elif result.get("executed"):
            status = "unverified"
            label_text += " (outcome unverified)"
        else:
            status = "failed"
            label_text += " (not executed)"
        if self._step_labels:
            ActivityChecklistCard.update_step_label(self._step_labels[-1], label_text, status=status)
        self.add_recent_action(label_text, success=status == "success")

    @Slot(str, bool)
    def _on_agent_finished(self, response: str, success: bool) -> None:
        """Called when the agent has completed the multi-step loop."""
        self.history.append(Message("assistant", response))

        if self._active_assistant_widget is not None:
            if self._active_checklist is not None:
                self._active_assistant_widget.set_outcome(response)
            else:
                self._active_assistant_widget.set_content(response)

        # Reflect the agent's tool evidence instead of treating every returned answer as success.
        self.living_orb.set_state(
            OrbState.SUCCESS if success else OrbState.ERROR,
            status_text="Task completed" if success else "Task partially complete or unverified",
        )

        # Final agent messages always go through the central delivery gateway.
        self.response_delivery.deliver(response, lambda _message: None)
        self.living_orb.set_state(OrbState.SPEAKING, status_text="Speaking...")
        self._monitor_speech_completion()

        self._scroll_to_bottom()

    @Slot(str)
    def _on_agent_error(self, error_message: str) -> None:
        """Called when agent execution encounters an error."""
        if self.history and self.history[-1].role == "user":
            self.history.pop()

        if self._active_assistant_widget is not None:
            self._active_assistant_widget.set_content(f"Error: {error_message}")

        self.living_orb.set_state(OrbState.ERROR, status_text="Action failed")
        safe_response = "Sorry, the action could not be completed."
        self.response_delivery.deliver(safe_response, lambda _message: None)
        self.living_orb.set_state(OrbState.SPEAKING, status_text="Speaking error response...")
        self._monitor_speech_completion()

        self._scroll_to_bottom()

    def stop_current_action(self) -> None:
        """Cancel ongoing agent execution or voice listening."""
        if self._current_agent_worker is not None and self._current_agent_worker.isRunning():
            self._current_agent_worker.stop()
            self._current_agent_worker.quit()

        if self._current_voice_worker is not None and self._current_voice_worker.isRunning():
            self._current_voice_worker.stop()
            self._current_voice_worker.quit()
        self.voice_mode_active = False

        if self.speech_queue is not None:
            self.speech_queue.clear()

        self.living_orb.set_state(OrbState.STOPPED, status_text="Stopped")
        QTimer.singleShot(1500, lambda: self.living_orb.set_state(OrbState.IDLE))

    def _monitor_speech_completion(self) -> None:
        """Track actual queue completion without blocking the UI thread."""
        self._speech_monitor_generation += 1
        generation = self._speech_monitor_generation
        QTimer.singleShot(100, lambda: self._check_speech_completion(generation))

    def _check_speech_completion(self, generation: int) -> None:
        if generation != self._speech_monitor_generation or self.speech_queue is None:
            return
        if not self.speech_queue.is_idle:
            QTimer.singleShot(100, lambda: self._check_speech_completion(generation))
            return
        error = self.speech_queue.last_error
        if error is not None and error is not self._shown_speech_error:
            self._shown_speech_error = error
            self.add_recent_action("Speech playback failed; see the app log.", success=False)
            self.living_orb.set_state(OrbState.ERROR, status_text="Speech playback failed")
            return
        if self.voice_mode_active:
            self._start_voice_capture()
        else:
            self.living_orb.set_state(OrbState.IDLE, status_text="Ready")

    # ========================================================================
    # Voice Interaction & Speech Callbacks
    # ========================================================================
    def _on_orb_clicked(self) -> None:
        """Use the orb itself as the single microphone start/stop control."""
        self._toggle_voice_mode()

    def _toggle_voice_mode(self) -> None:
        """Start or immediately stop the real microphone worker."""
        if self._current_agent_worker is not None and self._current_agent_worker.isRunning():
            self.living_orb.set_state(OrbState.WORKING, status_text="AURA is finishing the current request")
            return
        if self._current_voice_worker is not None and self._current_voice_worker.isRunning():
            self._current_voice_worker.stop()
            self._current_voice_worker = None
            self.voice_mode_active = False
            self.living_orb.set_state(OrbState.IDLE, status_text="Ready")
            return
        self.voice_mode_active = True
        self._start_voice_capture()

    def _start_voice_capture(self) -> None:
        """Start one listening window; continuous mode calls this after each turn."""
        if not self.voice_mode_active:
            return
        if self._current_agent_worker is not None and self._current_agent_worker.isRunning():
            return
        if self.speech_queue is not None and not self.speech_queue.is_idle:
            QTimer.singleShot(100, self._start_voice_capture)
            return
        if self._current_voice_worker is not None and self._current_voice_worker.isRunning():
            return
        if self.speech_recognizer is None:
            try:
                self.speech_recognizer = SpeechRecognizer()
            except Exception:
                self.voice_mode_active = False
                self.living_orb.set_state(OrbState.ERROR, status_text="Mic unavailable")
                return

        self.living_orb.set_state(OrbState.LISTENING, status_text="Listening for ‘Hello AURA’...")

        # Start VoiceWorker
        self._voice_capture_requested = False
        self._voice_restart_delay_ms = 150
        self._current_voice_worker = VoiceWorker(
            self.speech_recognizer,
            duration=self.settings.voice_listen_seconds,
        )
        self._current_voice_worker.audio_level.connect(self.living_orb.set_audio_level)
        self._current_voice_worker.transcription_ready.connect(self._on_voice_transcribed)
        self._current_voice_worker.voice_error.connect(self._on_voice_error)
        self._current_voice_worker.finished.connect(self._on_voice_capture_finished)
        self._current_voice_worker.start()

    @Slot()
    def _on_voice_capture_finished(self) -> None:
        """Restart only after the previous microphone thread has fully ended."""
        self._current_voice_worker = None
        if not self.voice_mode_active or self._voice_capture_requested:
            return
        if self._current_agent_worker is not None and self._current_agent_worker.isRunning():
            return
        QTimer.singleShot(self._voice_restart_delay_ms, self._start_voice_capture)

    @Slot(str)
    def _on_voice_transcribed(self, text: str) -> None:
        """Handle a wake word, then allow natural follow-up conversation."""
        if not self.voice_mode_active:
            return
        if not text.strip():
            self._voice_restart_delay_ms = 600
            self.living_orb.set_state(OrbState.LISTENING, status_text="I did not catch that. Say ‘Hello AURA’...")
            return
        wake = self.WAKE_WORD_PATTERN.search(text)
        follow_up_active = time.monotonic() < self._voice_follow_up_until
        if wake is None and not follow_up_active:
            self._voice_restart_delay_ms = 1800
            self.living_orb.set_state(
                OrbState.LISTENING,
                status_text=f"Heard: ‘{text}’. Say ‘Hello AURA’ followed by a request...",
            )
            return
        command = text[wake.end():].strip(" ,:;-\t") if wake is not None else text.strip()
        if not command:
            self._voice_follow_up_until = time.monotonic() + self.settings.voice_follow_up_seconds
            self.response_delivery.deliver("At your service. What would you like me to do?", lambda _message: None)
            return
        self._voice_follow_up_until = time.monotonic() + self.settings.voice_follow_up_seconds
        self._voice_capture_requested = True
        self.living_orb.set_state(
            OrbState.THINKING,
            status_text="Continuing conversation..." if wake is None else "Thinking...",
        )
        self.submit_request(command)

    @Slot(str)
    def _on_voice_error(self, err: str) -> None:
        self.voice_mode_active = False
        self.living_orb.set_state(OrbState.ERROR, status_text="Voice input failed")
        self.response_delivery.deliver("Voice input failed. Please check microphone access.", lambda _message: None)
        QTimer.singleShot(2000, lambda: self.living_orb.set_state(OrbState.IDLE))

    # ========================================================================
    # UI Helpers
    # ========================================================================
    def add_user_message(self, content: str) -> ChatMessageWidget:
        msg_widget = ChatMessageWidget("user", content)
        # Insert before bottom stretch
        self.chat_layout.insertWidget(self.chat_layout.count() - 1, msg_widget)
        self._scroll_to_bottom()
        return msg_widget

    def add_assistant_message(self, content: str) -> ChatMessageWidget:
        msg_widget = ChatMessageWidget("assistant", content)
        self.chat_layout.insertWidget(self.chat_layout.count() - 1, msg_widget)
        self._scroll_to_bottom()
        return msg_widget

    def add_recent_action(self, title: str, success: bool = True, time_str: Optional[str] = None) -> None:
        item = RecentActionItem(title, timestamp=time_str, success=success)
        self.recent_actions_container.insertWidget(0, item)
        # Keep recent list compact (max 8 items)
        if self.recent_actions_container.count() > 8:
            old_item = self.recent_actions_container.takeAt(self.recent_actions_container.count() - 1)
            if old_item.widget():
                old_item.widget().deleteLater()

    def _clear_recent_actions(self) -> None:
        while self.recent_actions_container.count() > 0:
            item = self.recent_actions_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _clear_history(self) -> None:
        self.history.clear()
        # Remove all messages from chat layout except stretch
        while self.chat_layout.count() > 1:
            item = self.chat_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _show_settings_dialog(self) -> None:
        self.add_assistant_message(
            f"Current Configuration:\n"
            f"• Provider: {self.settings.provider}\n"
            f"• Ollama Model: {self.settings.ollama_model} ({self.settings.ollama_url})\n"
            f"• Gemini Model: {self.settings.gemini_model}\n"
            f"• Cloud Access: {'Enabled' if self.settings.allow_cloud else 'Disabled'}\n"
            f"• Timeout: {self.settings.request_timeout}s"
        )

    def _scroll_to_bottom(self) -> None:
        QTimer.singleShot(30, lambda: self.scroll_area.verticalScrollBar().setValue(
            self.scroll_area.verticalScrollBar().maximum()
        ))
