"""Скриншоты интерфейса варианта 1 на PySide6.

Скрипт повторяет виджет-дерево C++-реализации и используется только для
получения изображений окна программы для отчёта.
"""

import ctypes
import sys
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class Widget(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Лабораторная работа № 2. Вариант 1")
        self.resize(340, 270)

        name_label = QLabel("Имя", self)
        surname_label = QLabel("Фамилия", self)
        patronymic_label = QLabel("Отчество", self)

        self.name_edit = QLineEdit(self)
        self.surname_edit = QLineEdit(self)
        self.patronymic_edit = QLineEdit(self)

        self.login_button = QPushButton("Вход", self)

        for label in (name_label, surname_label, patronymic_label):
            label.setFixedWidth(85)
            label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        name_row = QHBoxLayout()
        name_row.addWidget(name_label)
        name_row.addWidget(self.name_edit)

        surname_row = QHBoxLayout()
        surname_row.addWidget(surname_label)
        surname_row.addWidget(self.surname_edit)

        patronymic_row = QHBoxLayout()
        patronymic_row.addWidget(patronymic_label)
        patronymic_row.addWidget(self.patronymic_edit)

        main_layout = QVBoxLayout()
        main_layout.setContentsMargins(30, 25, 30, 25)
        main_layout.setSpacing(12)
        main_layout.addStretch()
        main_layout.addLayout(name_row)
        main_layout.addLayout(surname_row)
        main_layout.addLayout(patronymic_row)
        main_layout.addWidget(self.login_button)
        main_layout.addStretch()

        self.setLayout(main_layout)
        self.login_button.clicked.connect(self.on_login_clicked)

    def on_login_clicked(self):
        name = self.name_edit.text().strip()
        surname = self.surname_edit.text().strip()
        patronymic = self.patronymic_edit.text().strip()

        if not name or not surname or not patronymic:
            QMessageBox.warning(self, "Вход", "Заполните все поля!")
            return

        QMessageBox.information(
            self,
            "Вход",
            f"Добро пожаловать, {surname} {name} {patronymic}!",
        )


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def grab_window_with_frame(widget, path: Path) -> bool:
    """Снимок окна вместе с системной рамкой и заголовком (PrintWindow)."""
    if sys.platform != "win32":
        return False

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    hwnd = int(widget.winId())

    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return False

    hdc_window = user32.GetWindowDC(hwnd)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_window)
    bitmap = gdi32.CreateCompatibleBitmap(hdc_window, width, height)
    old_bitmap = gdi32.SelectObject(hdc_mem, bitmap)
    try:
        # PW_RENDERFULLCONTENT = 2: захват содержимого и оформления окна
        ok = user32.PrintWindow(hwnd, hdc_mem, 2)
        if not ok:
            return False

        header = BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        header.biWidth = width
        header.biHeight = -height  # отрицательная высота — строки сверху вниз
        header.biPlanes = 1
        header.biBitCount = 32
        header.biCompression = 0  # BI_RGB

        buffer = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(hdc_mem, bitmap, 0, height, buffer,
                        ctypes.byref(header), 0)
        image = QImage(buffer, width, height, width * 4,
                       QImage.Format_RGB32).copy()

        # Убираем невидимую тень вокруг окна (DWM extended frame bounds)
        extended = wintypes.RECT()
        result = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            hwnd, 9, ctypes.byref(extended), ctypes.sizeof(extended)
        )
        if result == 0:
            left = extended.left - rect.left
            top = extended.top - rect.top
            crop_width = extended.right - extended.left
            crop_height = extended.bottom - extended.top
            if (
                left >= 0 and top >= 0
                and left + crop_width <= width
                and top + crop_height <= height
            ):
                image = image.copy(left, top, crop_width, crop_height)
    finally:
        gdi32.SelectObject(hdc_mem, old_bitmap)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(hwnd, hdc_window)

    if image.isNull():
        return False
    print(f"{path.name}: PrintWindow {image.width()}x{image.height()}")
    return image.save(str(path))


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "window"
    outdir = Path(__file__).resolve().parent.parent / "report_assets"
    outdir.mkdir(parents=True, exist_ok=True)

    app = QApplication(sys.argv)
    window = Widget()
    window.show()
    window.raise_()
    window.activateWindow()

    if mode == "window":
        def capture():
            window.grab().save(str(outdir / "app_window_client.png"))
            if not grab_window_with_frame(window, outdir / "app_window.png"):
                print("PrintWindow не сработал — используется снимок клиентской области")
            window.close()
            app.quit()

        QTimer.singleShot(700, capture)

    elif mode == "result":
        def capture_dialog():
            dialog = QApplication.activeModalWidget()
            if dialog is not None:
                if not grab_window_with_frame(dialog, outdir / "app_message.png"):
                    dialog.grab().save(str(outdir / "app_message.png"))
                dialog.accept()
            window.close()
            app.quit()

        def fill_and_click():
            window.name_edit.setText("Артем")
            window.surname_edit.setText("Аралов")
            window.patronymic_edit.setText("Павлович")
            window.login_button.setFocus()
            QTimer.singleShot(600, capture_dialog)
            window.login_button.click()

        QTimer.singleShot(500, fill_and_click)

    elif mode == "filled":
        def fill():
            window.name_edit.setText("Артем")
            window.surname_edit.setText("Аралов")
            window.patronymic_edit.setText("Павлович")
            QTimer.singleShot(300, lambda: (window.grab().save(str(outdir / "app_filled.png")),
                                            window.close(), app.quit()))

        QTimer.singleShot(500, fill)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
