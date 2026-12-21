"""Main chat screen: conversation, composer, quick actions and command feed."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QImage, QKeyEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..constants import DEEPSEEK_MODELS, cache_dir
from ..core.models import AppState
from .icons import make_icon
from .reactor import WaveformWidget
from .widgets import (
    ActivityToast,
    ChatView,
    DigestCard,
    QuickActions,
    StatusPill,
    icon_button,
)


class ComposerEdit(QTextEdit):
    send_requested = Signal()
    image_pasted = Signal(QImage)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.matches(QKeySequence.StandardKey.Paste):
            clipboard = QApplication.clipboard()
            mime = clipboard.mimeData() if clipboard is not None else None
            if mime is not None and mime.hasImage():
                image = clipboard.image()
                if not image.isNull():
                    self.image_pasted.emit(image)
                    event.accept()
                    return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                super().keyPressEvent(event)
                return
            self.send_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class ChatPage(QWidget):
    send_text = Signal(str)
    ptt_pressed = Signal()
    screen_requested = Signal()
    cancel_requested = Signal()
    clear_requested = Signal()
    model_changed = Signal(str)
    quick_action = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Page")
        self._mic_active = False
        self._attachments: list[Path] = []
        self._pending_attachments: list[str] = []
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 16, 22, 18)
        layout.setSpacing(13)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(1)
        title = QLabel("Чат с Dekstor")
        title.setObjectName("Title")
        self.provider_label = QLabel("")
        self.provider_label.setObjectName("Small")
        self.provider_label.setToolTip("Активный провайдер ИИ")
        title_box.addWidget(title)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_row.addWidget(self.provider_label)
        title_row.addStretch(1)
        title_box.addLayout(title_row)
        header.addLayout(title_box)
        header.addStretch(1)
        self.status = StatusPill()
        header.addWidget(self.status)
        self.model_combo = QComboBox()
        self.model_combo.addItems(list(DEEPSEEK_MODELS))
        self.model_combo.setToolTip(
            "deepseek-chat — быстрый для обычных вопросов; "
            "deepseek-reasoner — сложные задачи, отвечает медленнее; "
            "deepseek-flash — анализ фото и документов"
        )
        self.model_combo.setMinimumWidth(160)
        self.model_combo.currentTextChanged.connect(self.model_changed.emit)
        header.addWidget(self.model_combo)
        self.clear_button = icon_button("trash", "Очистить историю чата", "#8194ad", 18)
        self.clear_button.clicked.connect(self.clear_requested.emit)
        header.addWidget(self.clear_button)
        layout.addLayout(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(11)
        self.chat = ChatView()
        self.chat.suggestion.connect(self.quick_action.emit)
        left_layout.addWidget(self.chat, 1)
        self.composer = self._build_composer()
        left_layout.addWidget(self.composer)
        self.activity = ActivityToast()
        left_layout.addWidget(self.activity)
        splitter.addWidget(left)

        right = QWidget()
        right.setMinimumWidth(255)
        right.setMaximumWidth(340)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(11)
        self.quick = QuickActions()
        self.quick.action_sent.connect(self.quick_action.emit)
        self.digest_card = DigestCard()
        self.digest_card.digest_requested.connect(lambda: self.quick_action.emit("Сводка дня"))
        right_layout.addWidget(self.quick)
        right_layout.addWidget(self.digest_card)
        right_layout.addStretch(1)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([760, 290])
        layout.addWidget(splitter, 1)

        hint = QLabel("Enter — отправить · Shift+Enter — новая строка · Ctrl+Alt+D — вопрос ИИ голосом")
        hint.setObjectName("Small")
        layout.addWidget(hint)

    def _build_composer(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("Composer")
        outside = QVBoxLayout(frame)
        outside.setContentsMargins(10, 8, 9, 8)
        outside.setSpacing(4)
        self.attachment_bar = QWidget()
        self.attachment_layout = QHBoxLayout(self.attachment_bar)
        self.attachment_layout.setContentsMargins(0, 0, 0, 0)
        self.attachment_layout.setSpacing(6)
        self.attachment_bar.setVisible(False)
        outside.addWidget(self.attachment_bar)
        self.upload_status = QLabel("")
        self.upload_status.setObjectName("Small")
        self.upload_status.setVisible(False)
        outside.addWidget(self.upload_status)

        layout = QHBoxLayout()
        layout.setSpacing(8)
        self.attach_button = QPushButton()
        self.attach_button.setIcon(make_icon("plus", "#31d6ff", 19))
        self.attach_button.setFixedSize(34, 34)
        self.attach_button.setToolTip("Прикрепить фото или документ")
        self.attach_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.attach_button.clicked.connect(self._pick_attachments)
        layout.addWidget(self.attach_button)
        self.screen_button = QPushButton()
        self.screen_button.setIcon(make_icon("search", "#31d6ff", 18))
        self.screen_button.setFixedSize(34, 34)
        self.screen_button.setToolTip(
            "Спросить ИИ о том, что на экране. Локально — без отправки в облако."
        )
        self.screen_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.screen_button.clicked.connect(self.screen_requested.emit)
        layout.addWidget(self.screen_button)
        self.mic_button = QPushButton()
        self.mic_button.setObjectName("MicButton")
        self.mic_button.setIcon(make_icon("mic", "#31d6ff", 20))
        self.mic_button.setFixedSize(38, 38)
        self.mic_button.setToolTip("Голос для ИИ — задать вопрос (Ctrl+Alt+D), локальные команды не выполняются")
        self.mic_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mic_button.clicked.connect(self.ptt_pressed.emit)
        layout.addWidget(self.mic_button)
        center = QVBoxLayout()
        center.setSpacing(0)
        self.edit = ComposerEdit()
        self.edit.setObjectName("ComposerEdit")
        self.edit.setPlaceholderText("Сообщение или вопрос ИИ…")
        self.edit.setFixedHeight(42)
        self.edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.edit.send_requested.connect(self._submit)
        self.edit.image_pasted.connect(self._save_pasted_image)
        self.edit.setAcceptDrops(False)
        center.addWidget(self.edit)
        self.waveform = WaveformWidget()
        self.waveform.setVisible(False)
        center.addWidget(self.waveform)
        layout.addLayout(center, 1)
        self.send_button = QPushButton()
        self.send_button.setObjectName("SendButton")
        self.send_button.setIcon(make_icon("send", "#04131d", 19))
        self.send_button.setFixedSize(36, 36)
        self.send_button.setToolTip("Отправить")
        self.send_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_button.clicked.connect(self._submit)
        layout.addWidget(self.send_button)
        self.cancel_button = QPushButton("■")
        self.cancel_button.setFixedSize(32, 32)
        self.cancel_button.setToolTip("Остановить запись, загрузку или ответ ИИ")
        self.cancel_button.setVisible(False)
        self.cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_button.clicked.connect(self.cancel_requested.emit)
        layout.addWidget(self.cancel_button)
        outside.addLayout(layout)
        return frame

    def set_provider(self, provider: str, model: str, ollama_model: str = "") -> None:
        is_local = provider == "ollama"
        self.model_combo.setEnabled(not is_local)
        self.model_combo.setToolTip(
            "Локальный провайдер Ollama. Модель выбирается в Настройки → ИИ."
            if is_local
            else "deepseek-chat — быстрый; deepseek-reasoner — рассуждения; deepseek-flash — фото/документы"
        )
        if is_local:
            self.provider_label.setText("🟢 Ollama · локально")
            self.provider_label.setStyleSheet("color: #42f5a7;")
            self.model_combo.setToolTip(f"Ollama: {ollama_model or model}")
        else:
            self.provider_label.setText("☁ DeepSeek")
            self.provider_label.setStyleSheet("color: #8194ad;")
            self.provider_label.setToolTip("Облачный DeepSeek. Требуется API-ключ.")
        self.provider_label.setVisible(True)

    def set_upload_status(self, text: str) -> None:
        self.upload_status.setText(text)
        self.upload_status.setVisible(bool(text))

    def clear_upload_status(self) -> None:
        self.upload_status.clear()
        self.upload_status.setVisible(False)

    def _add_paths(self, values: list[str]) -> None:
        for value in values:
            path = Path(value)
            if path in self._attachments or not path.is_file():
                continue
            if len(self._attachments) >= 5:
                break
            try:
                if path.stat().st_size > 25 * 1024 * 1024:
                    continue
            except OSError:
                continue
            self._attachments.append(path)
        self._rebuild_attachment_chips()

    def _pick_attachments(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Прикрепить файлы",
            "",
            "Изображения и документы (*.png *.jpg *.jpeg *.webp *.gif *.pdf *.docx *.doc *.pptx *.xlsx *.txt *.md *.csv *.json *.py *.log);;Все файлы (*)",
        )
        self._add_paths(paths)

    def _save_pasted_image(self, image: QImage) -> None:
        target = Path(cache_dir()) / f"pasted-{int(time.time() * 1000)}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        if image.save(str(target), "PNG"):
            self._add_paths([str(target)])

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [
            url.toLocalFile()
            for url in event.mimeData().urls()
            if url.isLocalFile()
        ]
        if paths:
            self._add_paths(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    def _remove_attachment(self, path: Path) -> None:
        if path in self._attachments:
            self._attachments.remove(path)
        self._rebuild_attachment_chips()

    def _rebuild_attachment_chips(self) -> None:
        while self.attachment_layout.count():
            item = self.attachment_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for path in self._attachments:
            chip = QLabel(f"📎 {path.name}")
            chip.setObjectName("Small")
            chip.setToolTip(str(path))
            self.attachment_layout.addWidget(chip)
            remove = QPushButton("×")
            remove.setFixedSize(20, 20)
            remove.setToolTip("Убрать вложение")
            remove.setCursor(Qt.CursorShape.PointingHandCursor)
            remove.clicked.connect(lambda checked=False, item=path: self._remove_attachment(item))
            self.attachment_layout.addWidget(remove)
        self.attachment_layout.addStretch(1)
        self.attachment_bar.setVisible(bool(self._attachments))

    def take_pending_attachments(self) -> list[str]:
        pending = list(self._pending_attachments)
        self._pending_attachments.clear()
        return pending

    def _submit(self) -> None:
        text = self.edit.toPlainText().strip()
        if not text and not self._attachments:
            return
        if not text:
            text = "Проанализируй прикреплённые файлы."
        self._pending_attachments = [str(path) for path in self._attachments]
        self._attachments.clear()
        self._rebuild_attachment_chips()
        self.edit.clear()
        self.send_text.emit(text)

    def insert_text(self, text: str) -> None:
        self.edit.setPlainText(text)
        self.edit.setFocus()
        cursor = self.edit.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.edit.setTextCursor(cursor)

    def set_state(self, state: str) -> None:
        self.status.set_state(state)
        self.chat.hero_reactor.set_state(state)
        listening = state == AppState.LISTENING.value
        self.cancel_button.setVisible(
            state in {AppState.LISTENING.value, AppState.THINKING.value, AppState.SPEAKING.value}
        )
        self.waveform.setVisible(listening)
        self.waveform.set_active(listening)
        self.mic_button.setProperty("recording", listening)
        self.mic_button.style().unpolish(self.mic_button)
        self.mic_button.style().polish(self.mic_button)
        if state in {AppState.THINKING.value, AppState.SPEAKING.value}:
            self.send_button.setEnabled(False)
        else:
            self.send_button.setEnabled(True)

    def set_level(self, level: float) -> None:
        self.waveform.set_level(level)
        self.chat.hero_reactor.set_level(level)

    def set_mic_active(self, active: bool) -> None:
        self._mic_active = active
        self.mic_button.setToolTip(
            "● Записываю вопрос для ИИ…"
            if active
            else "Голос для ИИ — задать вопрос (Ctrl+Alt+D), локальные команды не выполняются"
        )

    def set_model(self, model: str) -> None:
        index = self.model_combo.findText(model)
        if index >= 0:
            self.model_combo.blockSignals(True)
            self.model_combo.setCurrentIndex(index)
            self.model_combo.blockSignals(False)

    def add_feed(self, text: str, success: bool = True) -> None:
        self.activity.show_message(text, success)

    def set_digest_date(self, value: str) -> None:
        self.digest_card.set_date(value)

    def set_quick_actions(self, actions: list[dict[str, str]]) -> None:
        self.quick.set_actions(actions)

    def clear_chat(self) -> None:
        self.chat.clear()
