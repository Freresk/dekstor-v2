"""Small modal dialog for one IMAP email account."""

from __future__ import annotations

import uuid
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from .icons import make_icon
from .widgets import primary_button

_IMAP_PRESETS = [
    ("Яндекс Почта", "imap.yandex.ru", 993),
    ("Mail.ru", "imap.mail.ru", 993),
    ("Gmail", "imap.gmail.com", 993),
    ("Outlook / Hotmail", "outlook.office365.com", 993),
    ("Другой IMAP-сервер", "", 993),
]


class EmailAccountDialog(QDialog):
    def __init__(self, parent=None, account: dict[str, Any] | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Почтовый ящик")
        self.resize(560, 520)
        self.account = dict(account or {})
        self.result_account: dict[str, Any] | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 16)
        root.setSpacing(10)

        title = QLabel("Подключение почты по IMAP")
        title.setObjectName("Title")
        root.addWidget(title)
        info = QLabel(
            "Dekstor читает только отправителя, тему и дату писем. Письма не "
            "отмечаются прочитанными, тела писем не сохраняются. Пароль хранится "
            "в Windows Credential Manager, а не в config.json."
        )
        info.setWordWrap(True)
        info.setObjectName("Muted")
        root.addWidget(info)

        form = QFormLayout()
        form.setSpacing(8)
        self.label = QLineEdit()
        self.label.setPlaceholderText("Например: Рабочая почта")
        form.addRow("Название", self.label)
        self.email = QLineEdit()
        self.email.setPlaceholderText("name@yandex.ru")
        form.addRow("Email / логин", self.email)
        self.preset = QComboBox()
        for name, host, port in _IMAP_PRESETS:
            self.preset.addItem(name, (host, port))
        self.preset.currentIndexChanged.connect(self._preset_changed)
        form.addRow("Сервис", self.preset)
        self.host = QLineEdit()
        self.host.setPlaceholderText("imap.yandex.ru")
        form.addRow("IMAP-сервер", self.host)
        self.port = QLineEdit()
        self.port.setPlaceholderText("993")
        form.addRow("Порт (SSL)", self.port)
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText(
            "Оставьте пустым, чтобы сохранить текущий пароль"
            if self.account.get("id")
            else "Пароль приложения"
        )
        form.addRow("Пароль приложения", self.password)
        self.enabled = QCheckBox("Включать этот ящик в сводку")
        self.enabled.setChecked(True)
        form.addRow("", self.enabled)
        root.addLayout(form)

        help_box = QLabel(
            "Как включить доступ и где взять пароль:\n"
            "• Яндекс: сначала в Почте откройте Настройки → Почтовые программы → "
            "разрешите доступ почтовым клиентам (IMAP) и сохраните. Затем id.yandex.ru → "
            "Безопасность → Пароли приложений → создайте пароль именно для «Почты».\n"
            "• Mail.ru: account.mail.ru → Безопасность → Пароли для внешних приложений.\n"
            "В логине указывайте полный email. Обычный пароль от аккаунта не подойдёт и небезопасен."
        )
        help_box.setWordWrap(True)
        help_box.setObjectName("Small")
        root.addWidget(help_box)
        hint = QLabel(
            "Gmail/Outlook: включите двухфакторную защиту и пароль приложения, "
            "если сервис его разрешает. OAuth для Gmail/Outlook появится позже."
        )
        hint.setWordWrap(True)
        hint.setObjectName("Small")
        root.addWidget(hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Сохранить")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        root.addWidget(buttons)

        self._load()

    def _load(self) -> None:
        account = self.account
        self.label.setText(str(account.get("label", "")))
        self.email.setText(str(account.get("email", "")))
        host = str(account.get("imap_host", ""))
        port = str(account.get("imap_port", 993))
        self.host.setText(host)
        self.port.setText(port)
        for index in range(self.preset.count()):
            preset_host, _ = self.preset.itemData(index)
            if preset_host and preset_host == host:
                self.preset.setCurrentIndex(index)
                break
        self.enabled.setChecked(bool(account.get("enabled", True)))

    def _preset_changed(self) -> None:
        host, port = self.preset.currentData()
        if host:
            self.host.setText(host)
            self.port.setText(str(port))

    def _accept(self) -> None:
        email = self.email.text().strip()
        host = self.host.text().strip()
        try:
            port = int(self.port.text().strip() or "993")
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Почта", "Порт должен быть числом от 1 до 65535.")
            return
        if not email or "@" not in email:
            QMessageBox.warning(self, "Почта", "Введите email-адрес.")
            return
        if not host:
            QMessageBox.warning(self, "Почта", "Введите IMAP-сервер.")
            return
        if not self.account.get("id") and not self.password.text().strip():
            QMessageBox.warning(
                self,
                "Почта",
                "Для нового ящика нужен пароль приложения. Обычный пароль не используйте.",
            )
            return
        self.result_account = {
            "id": self.account.get("id") or uuid.uuid4().hex[:10],
            "label": self.label.text().strip() or email,
            "email": email,
            "imap_host": host,
            "imap_port": port,
            "username": email,
            "enabled": self.enabled.isChecked(),
            "password": self.password.text().strip(),
        }
        self.accept()
