"""Reusable visual building blocks: cards, bubbles, chat and quick actions."""

from __future__ import annotations

import html
import time
from datetime import datetime

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpacerItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..core.models import AppState
from .icons import make_icon
from .reactor import ReactorWidget

STATE_LABELS = {
    AppState.IDLE.value: "Готов",
    AppState.LISTENING.value: "Слушаю",
    AppState.THINKING.value: "Думаю",
    AppState.SPEAKING.value: "Говорю",
    AppState.ERROR.value: "Ошибка",
}


def card(parent: QWidget | None = None) -> QFrame:
    frame = QFrame(parent)
    frame.setProperty("card", True)
    return frame


def icon_button(name: str, tooltip: str, color: str = "#8194ad", size: int = 18) -> QPushButton:
    button = QPushButton()
    button.setProperty("iconButton", True)
    button.setIcon(make_icon(name, color, size))
    button.setIconSize(QSize(size, size))
    button.setToolTip(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


def primary_button(text: str, icon: str | None = None) -> QPushButton:
    button = QPushButton(text)
    button.setProperty("role", "primary")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon:
        button.setIcon(make_icon(icon, "#04131d", 16))
    return button


def ghost_button(text: str, icon: str | None = None) -> QPushButton:
    button = QPushButton(text)
    button.setProperty("role", "ghost")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon:
        button.setIcon(make_icon(icon, "#8194ad", 16))
    return button


class StatusPill(QLabel):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("● Готов", parent)
        self.setObjectName("Badge")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumWidth(84)
        self.setFixedHeight(28)

    def set_state(self, state: str) -> None:
        label = STATE_LABELS.get(state, state)
        colors = {
            "idle": "#42f5a7",
            "listening": "#42f5a7",
            "thinking": "#a78bfa",
            "speaking": "#ffbf5a",
            "error": "#ff6b7a",
        }
        color = colors.get(state, "#31d6ff")
        self.setText(f"<span style='color:{color}'>●</span> {label}")


class MessageBubble(QFrame):
    copy_requested = Signal(str)

    def __init__(self, role: str, text: str = "", model: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.role = role
        self._text = text
        self._streaming = False
        self.setObjectName(
            "BubbleUser" if role == "user" else ("BubbleSystem" if role == "system" else "BubbleAssistant")
        )
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 11, 16, 12)
        outer.setSpacing(5)
        header = QHBoxLayout()
        header.setSpacing(7)
        self.name_label = QLabel("Вы" if role == "user" else ("Dekstor" if role == "assistant" else "Система"))
        font = QFont()
        font.setBold(True)
        font.setPointSizeF(9.0)
        self.name_label.setFont(font)
        self.name_label.setStyleSheet("color: #31d6ff;" if role == "assistant" else "")
        header.addWidget(self.name_label)
        header.addStretch(1)
        self.time_label = QLabel(datetime.now().strftime("%H:%M"))
        self.time_label.setObjectName("Small")
        header.addWidget(self.time_label)
        self.copy_button = icon_button("copy", "Копировать сообщение", "#8194ad", 15)
        self.copy_button.clicked.connect(self._copy)
        self.copy_button.setFixedSize(26, 26)
        header.addWidget(self.copy_button)
        outer.addLayout(header)
        self.body = QTextBrowser(self)
        self.body.setOpenExternalLinks(True)
        self.body.setFrameShape(QFrame.Shape.NoFrame)
        self.body.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.body.setMinimumHeight(24)
        self.body.setMaximumHeight(900)
        self.body.document().setDocumentMargin(2)
        self.body.document().documentLayout().documentSizeChanged.connect(self._resize_to_document)
        outer.addWidget(self.body)
        self.set_text(text)
        if role == "user":
            self.body.setStyleSheet("QTextBrowser { background: transparent; }")
            self.copy_button.setVisible(True)

    def set_text(self, text: str) -> None:
        self._text = text
        if self.role == "assistant" and not self._streaming:
            self.body.setMarkdown(text)
        else:
            self.body.setPlainText(text)
        self._resize_to_document()

    def begin_stream(self) -> None:
        self._streaming = True
        self._text = ""
        self.body.setPlainText("")
        self.time_label.setText("печатает…")

    def append_delta(self, delta: str) -> None:
        self._streaming = True
        self._text += delta
        cursor = self.body.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(delta)
        self.body.setTextCursor(cursor)
        self._resize_to_document()

    def finish_stream(self, final_text: str | None = None) -> None:
        if final_text is not None:
            self._text = final_text
        self._streaming = False
        self.body.setMarkdown(self._text or "…")
        self.time_label.setText(datetime.now().strftime("%H:%M"))
        self._resize_to_document()

    def _resize_to_document(self, *_args) -> None:
        width = max(160, self.body.viewport().width())
        self.body.document().setTextWidth(width)
        height = self.body.document().size().height() + 12
        self.body.setFixedHeight(int(max(26, min(900, height))))
        self.updateGeometry()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        QTimer.singleShot(0, self._resize_to_document)

    def _copy(self) -> None:
        QApplication.clipboard().setText(self._text)
        self.copy_button.setToolTip("Скопировано")
        QTimer.singleShot(1200, lambda: self.copy_button.setToolTip("Копировать сообщение"))


class ChatView(QWidget):
    suggestion = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._stream_bubble: MessageBubble | None = None
        self._messages = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.container = QWidget()
        self.container.setObjectName("ChatContainer")
        self.messages_layout = QVBoxLayout(self.container)
        self.messages_layout.setContentsMargins(6, 4, 12, 14)
        self.messages_layout.setSpacing(11)
        self.welcome = self._build_welcome()
        self._top_spacer = QSpacerItem(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        self._top_spacer_active = True
        self.messages_layout.addItem(self._top_spacer)
        self.messages_layout.addWidget(self.welcome)
        self.messages_layout.addStretch(1)
        self.messages_layout.setStretch(0, 1)
        self.messages_layout.setStretch(2, 1)
        self.scroll.setWidget(self.container)
        self.scroll.viewport().setAutoFillBackground(False)
        self.scroll.viewport().setStyleSheet("background: transparent;")
        self.container.setAutoFillBackground(False)
        layout.addWidget(self.scroll, 1)

    def _build_welcome(self) -> QWidget:
        frame = card()
        frame.setMaximumHeight(310)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(8)
        top = QHBoxLayout()
        self.hero_reactor = ReactorWidget(size=104)
        top.addWidget(self.hero_reactor)
        text_box = QVBoxLayout()
        title = QLabel("Dekstor на связи")
        title.setObjectName("Title")
        subtitle = QLabel(
            "Говорите или пишите. Понимаю русский, управляю Windows, открываю приложения и отвечаю через DeepSeek."
        )
        subtitle.setObjectName("Muted")
        subtitle.setWordWrap(True)
        text_box.addWidget(title)
        text_box.addWidget(subtitle)
        text_box.addStretch(1)
        top.addLayout(text_box, 1)
        layout.addLayout(top)
        layout.addSpacing(4)
        chips = QHBoxLayout()
        chips.setSpacing(8)
        for text in ("Открой YouTube", "Сделай скриншот", "Который час", "Что ты умеешь?"):
            button = QPushButton(text)
            button.setProperty("role", "ghost")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False, value=text: self._suggest(value))
            chips.addWidget(button)
        chips.addStretch(1)
        layout.addLayout(chips)
        return frame

    def _suggest(self, text: str) -> None:
        self.suggestion.emit(text)

    def add_message(self, role: str, text: str, model: str = "") -> MessageBubble:
        if self._messages == 0:
            if self._top_spacer_active:
                self.messages_layout.removeItem(self._top_spacer)
                self._top_spacer_active = False
            self.welcome.hide()
        bubble = MessageBubble(role, text, model, self.container)
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, bubble)
        self._messages += 1
        self.scroll_to_bottom()
        return bubble

    def begin_stream(self, model: str = "") -> MessageBubble:
        if self._stream_bubble is not None:
            self.finish_stream()
        self._stream_bubble = self.add_message("assistant", "", model)
        self._stream_bubble.begin_stream()
        return self._stream_bubble

    def append_delta(self, delta: str) -> None:
        if self._stream_bubble is None:
            self.begin_stream()
        assert self._stream_bubble is not None
        self._stream_bubble.append_delta(delta)
        self.scroll_to_bottom()

    def finish_stream(self, text: str | None = None) -> None:
        if self._stream_bubble is not None:
            self._stream_bubble.finish_stream(text)
            self._stream_bubble = None
            self.scroll_to_bottom()

    def set_reasoning(self, text: str) -> None:
        del text  # Reasoner output is shown in the final answer when needed.

    def clear(self) -> None:
        self._stream_bubble = None
        for index in reversed(range(self.messages_layout.count())):
            item = self.messages_layout.itemAt(index)
            widget = item.widget() if item is not None else None
            if widget is not None and widget is not self.welcome:
                self.messages_layout.takeAt(index)
                widget.deleteLater()
        if not self._top_spacer_active:
            self.messages_layout.insertItem(0, self._top_spacer)
            self.messages_layout.setStretch(0, 1)
            self._top_spacer_active = True
        self.welcome.show()
        self._messages = 0

    def count(self) -> int:
        return self._messages

    def scroll_to_bottom(self) -> None:
        QTimer.singleShot(25, self._scroll_now)

    def _scroll_now(self) -> None:
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def fade_in(self) -> None:
        effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b"opacity", self)
        animation.setDuration(260)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(lambda: self.setGraphicsEffect(None))
        self._fade_animation = animation
        animation.start()


class DigestCard(QFrame):
    """Compact right-panel card replacing the old permanent command feed."""

    digest_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("DigestCard")
        self.setProperty("card", True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 15, 16, 15)
        layout.setSpacing(9)
        title_row = QHBoxLayout()
        title = QLabel("Сводка дня")
        title.setObjectName("Subtitle")
        title_row.addWidget(title)
        title_row.addStretch(1)
        icon = QLabel("📰")
        icon.setObjectName("Small")
        title_row.addWidget(icon)
        layout.addLayout(title_row)
        self.status = QLabel("Ещё не собрана")
        self.status.setObjectName("Small")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        note = QLabel("Новости, погода, почта, игры и скидки Steam — коротко и по блокам.")
        note.setObjectName("Small")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.button = QPushButton("Собрать сводку")
        self.button.setIcon(make_icon("globe", "#31d6ff", 16))
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setToolTip("Собрать сводку сейчас (также работает команда «сводка дня»)")
        self.button.clicked.connect(self.digest_requested.emit)
        layout.addWidget(self.button)

    def set_date(self, value: str) -> None:
        value = (value or "").strip()
        if not value:
            self.status.setText("Ещё не собрана")
            return
        try:
            parsed = datetime.strptime(value[:10], "%Y-%m-%d")
            months = [
                "января", "февраля", "марта", "апреля", "мая", "июня",
                "июля", "августа", "сентября", "октября", "ноября", "декабря",
            ]
            self.status.setText(f"Последняя: {parsed.day} {months[parsed.month - 1]}")
        except ValueError:
            self.status.setText(f"Последняя: {value}")


class ActivityToast(QFrame):
    """Transient status line for command/notification feedback.

    The old permanent command feed was rarely read; important results now go
    into the chat, while short statuses appear here and disappear automatically.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ActivityToast")
        self.setVisible(False)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(11, 6, 11, 6)
        layout.setSpacing(8)
        self.dot = QLabel("●")
        self.dot.setObjectName("Small")
        layout.addWidget(self.dot)
        self.label = QLabel("")
        self.label.setObjectName("Small")
        self.label.setWordWrap(True)
        layout.addWidget(self.label, 1)
        self._generation = 0

    def show_message(self, text: str, success: bool = True) -> None:
        self._generation += 1
        generation = self._generation
        self.dot.setStyleSheet(
            f"color: {'#42f5a7' if success else '#ff6b7a'}; font-size: 10px;"
        )
        self.label.setText(str(text))
        self.setVisible(True)
        QTimer.singleShot(8000, lambda: self._hide(generation))

    def _hide(self, generation: int) -> None:
        if generation == self._generation:
            self.setVisible(False)


QUICK_ACTION_DEFS = [
    {
        "key": "builtin:youtube", "icon": "bolt", "text": "YouTube",
        "prompt": "Открой YouTube", "description": "Открыть YouTube",
    },
    {
        "key": "builtin:search", "icon": "search", "text": "Поиск",
        "prompt": "Найди в ютубе котиков", "description": "Поиск в интернете",
    },
    {
        "key": "builtin:quieter", "icon": "volume", "text": "Тише",
        "prompt": "Тише", "description": "Убавить громкость",
    },
    {
        "key": "builtin:screenshot", "icon": "mic", "text": "Скриншот",
        "prompt": "Сделай скриншот", "description": "Сделать скриншот",
    },
    {
        "key": "builtin:help", "icon": "scenario", "text": "Помощь",
        "prompt": "Что ты умеешь?", "description": "Что умеет Dekstor",
    },
    {
        "key": "builtin:new_chat", "icon": "spark", "text": "Новый чат",
        "prompt": "__new_chat__", "description": "Очистить историю чата",
    },
]
DEFAULT_QUICK_ACTIONS = [item["key"] for item in QUICK_ACTION_DEFS]


class QuickActions(QFrame):
    action_sent = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(16, 15, 16, 15)
        self._layout.setSpacing(10)
        title = QLabel("Быстрые действия")
        title.setObjectName("Subtitle")
        self._layout.addWidget(title)
        self._host = QWidget()
        self._host_layout = QVBoxLayout(self._host)
        self._host_layout.setContentsMargins(0, 0, 0, 0)
        self._host_layout.setSpacing(0)
        self._layout.addWidget(self._host)
        self._layout.addStretch(1)
        self.set_actions([])

    def _clear_host(self) -> None:
        while self._host_layout.count():
            item = self._host_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def set_actions(self, actions: list[dict[str, str]]) -> None:
        self._clear_host()
        if not actions:
            empty = QLabel("Выберите действия в Настройках → Быстрые действия.")
            empty.setObjectName("Small")
            empty.setWordWrap(True)
            self._host_layout.addWidget(empty)
            return
        board = QWidget()
        grid = QHBoxLayout(board)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(8)
        left = QVBoxLayout()
        right = QVBoxLayout()
        left.setSpacing(8)
        right.setSpacing(8)
        for index, action in enumerate(actions):
            button = QPushButton(action["text"])
            button.setIcon(make_icon(action.get("icon", "bolt"), "#31d6ff", 16))
            button.setProperty("role", "ghost")
            button.setToolTip(action.get("prompt", action["text"]))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.setStyleSheet("text-align: left; padding: 8px 10px;")
            prompt = action.get("prompt", action["text"])
            button.clicked.connect(
                lambda checked=False, value=prompt: self.action_sent.emit(value)
            )
            (left if index % 2 == 0 else right).addWidget(button)
        grid.addLayout(left, 1)
        grid.addLayout(right, 1)
        self._host_layout.addWidget(board)


class CommandFeed(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("card", True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 15, 16, 15)
        layout.setSpacing(8)
        header = QHBoxLayout()
        title = QLabel("Лента команд")
        title.setObjectName("Subtitle")
        header.addWidget(title)
        header.addStretch(1)
        self.clear_button = icon_button("trash", "Очистить ленту", "#65788f", 15)
        self.clear_button.clicked.connect(self.clear)
        header.addWidget(self.clear_button)
        layout.addLayout(header)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setMaximumHeight(250)
        self.container = QWidget()
        self.list_layout = QVBoxLayout(self.container)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(6)
        self.empty = QLabel("Здесь появятся выполненные команды.")
        self.empty.setObjectName("Small")
        self.empty.setWordWrap(True)
        self.list_layout.addWidget(self.empty)
        self.list_layout.addStretch(1)
        self.scroll.setWidget(self.container)
        self.scroll.viewport().setAutoFillBackground(False)
        self.scroll.viewport().setStyleSheet("background: transparent;")
        self.container.setAutoFillBackground(False)
        self.scroll.setStyleSheet("background: transparent; border: none;")
        layout.addWidget(self.scroll)
        self._count = 0

    def add_result(self, text: str, success: bool = True) -> None:
        self.empty.hide()
        row = QFrame()
        row.setStyleSheet("QFrame { background: transparent; }")
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 1, 0, 1)
        row_layout.setSpacing(7)
        dot = QLabel("●")
        dot.setStyleSheet(f"color: {'#42f5a7' if success else '#ff6b7a'}; font-size: 10px;")
        row_layout.addWidget(dot)
        label = QLabel(text)
        label.setWordWrap(True)
        label.setObjectName("Small")
        row_layout.addWidget(label, 1)
        stamp = QLabel(datetime.now().strftime("%H:%M"))
        stamp.setObjectName("Small")
        row_layout.addWidget(stamp)
        self.list_layout.insertWidget(max(0, self.list_layout.count() - 1), row)
        self._count += 1
        while self._count > 40:
            item = self.list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            self._count -= 1
        QTimer.singleShot(20, self._scroll)

    def _scroll(self) -> None:
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def clear(self) -> None:
        for index in reversed(range(self.list_layout.count())):
            item = self.list_layout.itemAt(index)
            widget = item.widget() if item is not None else None
            if widget is not None and widget is not self.empty:
                widget.deleteLater()
                self.list_layout.takeAt(index)
        self._count = 0
        self.empty.show()
