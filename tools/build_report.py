"""Сборка отчёта по лабораторной работе № 2 (вариант 1)."""

from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor


ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "report_assets"
MEDIA = ROOT / "docx_media"
OUTPUT = ROOT / "Отчет_ЛР2_Вариант1.docx"

FONT = "Times New Roman"
CODE_FONT = "Consolas"


def set_run_font(run, name=FONT, size=14, bold=None, italic=None, color=None):
    run.font.name = name
    run.font.size = Pt(size)
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), name)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if color is not None:
        run.font.color.rgb = RGBColor.from_string(color)


def add_body(text, first_line_indent=1.25):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    fmt = p.paragraph_format
    fmt.first_line_indent = Cm(first_line_indent)
    fmt.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(0)
    run = p.add_run(text)
    set_run_font(run, size=14)
    return p


def add_numbered(text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    fmt = p.paragraph_format
    fmt.first_line_indent = Cm(1.25)
    fmt.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(0)
    run = p.add_run(text)
    set_run_font(run, size=14)
    return p


def add_h1(text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fmt = p.paragraph_format
    fmt.first_line_indent = Cm(0)
    fmt.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    fmt.space_before = Pt(12)
    fmt.space_after = Pt(6)
    fmt.keep_with_next = True
    run = p.add_run(text.upper())
    set_run_font(run, size=14, bold=True)
    return p


def add_h2(text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    fmt = p.paragraph_format
    fmt.first_line_indent = Cm(0)
    fmt.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    fmt.space_before = Pt(10)
    fmt.space_after = Pt(4)
    fmt.keep_with_next = True
    run = p.add_run(text)
    set_run_font(run, size=14, bold=True)
    return p


def add_caption(text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fmt = p.paragraph_format
    fmt.first_line_indent = Cm(0)
    fmt.line_spacing_rule = WD_LINE_SPACING.SINGLE
    fmt.space_before = Pt(4)
    fmt.space_after = Pt(10)
    run = p.add_run(text)
    set_run_font(run, size=12)
    return p


def add_table_caption(text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fmt = p.paragraph_format
    fmt.first_line_indent = Cm(0)
    fmt.line_spacing_rule = WD_LINE_SPACING.SINGLE
    fmt.space_before = Pt(8)
    fmt.space_after = Pt(4)
    fmt.keep_with_next = True
    run = p.add_run(text)
    set_run_font(run, size=12)
    return p


def add_figure(filename, caption, width_cm, before=6, after=0):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fmt = p.paragraph_format
    fmt.first_line_indent = Cm(0)
    fmt.line_spacing_rule = WD_LINE_SPACING.SINGLE
    fmt.space_before = Pt(before)
    fmt.space_after = Pt(after)
    fmt.keep_with_next = True
    run = p.add_run()
    run.add_picture(str(filename), width=Cm(width_cm))
    add_caption(caption)


def add_code_line(text):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    fmt = p.paragraph_format
    fmt.first_line_indent = Cm(0)
    fmt.left_indent = Cm(1.25)
    fmt.line_spacing_rule = WD_LINE_SPACING.SINGLE
    fmt.space_before = Pt(3)
    fmt.space_after = Pt(3)
    run = p.add_run(text)
    set_run_font(run, name=CODE_FONT, size=11)
    return p


def style_cell(cell, text, bold=False, align=WD_ALIGN_PARAGRAPH.LEFT):
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = align
    fmt = p.paragraph_format
    fmt.first_line_indent = Cm(0)
    fmt.line_spacing_rule = WD_LINE_SPACING.SINGLE
    fmt.space_before = Pt(1)
    fmt.space_after = Pt(1)
    run = p.add_run(text)
    set_run_font(run, size=12, bold=bold)


def add_table(caption, headers, rows, widths):
    add_table_caption(caption)
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False

    header_row = table.rows[0]
    for index, header in enumerate(headers):
        cell = header_row.cells[index]
        cell.width = Cm(widths[index])
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        style_cell(cell, header, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)

    tr_pr = header_row._tr.get_or_add_trPr()
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    tr_pr.append(repeat)

    for row_data in rows:
        row = table.add_row()
        for index, value in enumerate(row_data):
            cell = row.cells[index]
            cell.width = Cm(widths[index])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            style_cell(cell, value)

    for index, width in enumerate(widths):
        table.columns[index].width = Cm(width)

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(0)
    spacer.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
    return table


def add_page_number_footer(section):
    footer = section.footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Cm(0)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)

    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    run = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    rfonts = OxmlElement("w:rFonts")
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), FONT)
    rpr.append(rfonts)
    size = OxmlElement("w:sz")
    size.set(qn("w:val"), "24")
    rpr.append(size)
    run.append(rpr)
    text = OxmlElement("w:t")
    text.text = "1"
    run.append(text)
    field.append(run)
    p._p.append(field)


def setup_document():
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(3.0)
    section.right_margin = Cm(1.5)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    section.header_distance = Cm(1.0)
    section.footer_distance = Cm(1.0)

    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(14)
    normal_rpr = normal.element.get_or_add_rPr()
    normal_rfonts = normal_rpr.find(qn("w:rFonts"))
    if normal_rfonts is None:
        normal_rfonts = OxmlElement("w:rFonts")
        normal_rpr.insert(0, normal_rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        normal_rfonts.set(qn(attr), FONT)
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)

    section.different_first_page_header_footer = True
    add_page_number_footer(section)
    return doc, section


doc, section = setup_document()

# ----------------------------- Титульный лист -----------------------------

for _ in range(3):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE


def cover_line(text, size=14, bold=False, before=0, after=0, spacing=1.15):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fmt = p.paragraph_format
    fmt.first_line_indent = Cm(0)
    fmt.line_spacing = spacing
    fmt.space_before = Pt(before)
    fmt.space_after = Pt(after)
    run = p.add_run(text)
    set_run_font(run, size=size, bold=bold)
    return p


cover_line("ОТЧЁТ", size=16, bold=True, after=2)
cover_line("по лабораторной работе № 2", size=14, after=24)
cover_line("Разработка типовых интерфейсов", size=16, bold=True, after=2)
cover_line("с помощью фреймворка Qt", size=16, bold=True, after=20)
cover_line("Вариант 1", size=14, bold=True, after=0)

for _ in range(6):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE

for label in ("Выполнил(а): ______________________",
              "Группа: ____________________________",
              "Проверил(а): ______________________"):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    fmt = p.paragraph_format
    fmt.first_line_indent = Cm(0)
    fmt.left_indent = Cm(7.0)
    fmt.line_spacing = 1.5
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(0)
    run = p.add_run(label)
    set_run_font(run, size=14)

for _ in range(5):
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE

cover_line("2026", size=14)
doc.add_page_break()

# ----------------------------- 1. Цель работы -----------------------------

add_h1("1 Цель работы")
add_body("Цель работы — разработать типовой интерфейс с помощью фреймворка Qt, "
         "закрепить навыки применения виджетов, менеджеров компоновки и механизма "
         "сигналов и слотов.")
add_body("Для достижения цели необходимо решить следующие задачи:")
add_numbered("1) изучить назначение основных классов Qt Widgets;")
add_numbered("2) спроектировать окно по варианту 1 с полями «Имя», «Фамилия», "
             "«Отчество» и кнопкой «Вход»;")
add_numbered("3) реализовать проверку заполнения полей и вывод приветствия;")
add_numbered("4) оформить отчёт со скриншотами кода и результата работы.")

# ----------------------- 2. Теоретические сведения -----------------------

add_h1("2 Краткие теоретические сведения")
add_h2("2.1 Виджеты Qt")
add_body("Модуль Qt Widgets предоставляет набор классов для создания классических "
         "пользовательских интерфейсов. Базовым классом всех виджетов является "
         "QWidget: он обеспечивает отображение на экране и обработку событий ввода. "
         "Виджет, не встроенный в родительский виджет, считается самостоятельным окном "
         "верхнего уровня.")
add_body("В работе используются следующие классы: QLabel (надпись), QLineEdit "
         "(однострочное поле ввода), QPushButton (командная кнопка), QMessageBox "
         "(диалоговое окно с сообщением), QString (строка). Их назначение кратко "
         "приведено в таблице 1.")
add_table(
    "Таблица 1 — Основные классы Qt, использованные в работе",
    ["Класс", "Назначение"],
    [
        ("QWidget", "Базовый класс всех виджетов; обеспечивает отображение и обработку событий"),
        ("QLabel", "Надпись для вывода текста или изображения"),
        ("QLineEdit", "Однострочное поле ввода текста"),
        ("QPushButton", "Командная кнопка"),
        ("QVBoxLayout", "Менеджер компоновки: размещает элементы по вертикали"),
        ("QHBoxLayout", "Менеджер компоновки: размещает элементы по горизонтали"),
        ("QMessageBox", "Диалоговое окно для вывода сообщений и предупреждений"),
        ("QString", "Класс для хранения и обработки строк"),
    ],
    [3.8, 12.4],
)

add_h2("2.2 Менеджеры компоновки")
add_body("Менеджеры компоновки автоматически позиционируют дочерние виджеты и "
         "изменяют их размеры при изменении размеров окна. Основные менеджеры: "
         "QVBoxLayout (вертикальный), QHBoxLayout (горизонтальный), QGridLayout "
         "(сетка) и QFormLayout (форма «метка — поле»). В данной работе применяются "
         "первые два.")
add_body("Метод addWidget() добавляет в компоновку виджет, а addLayout() — "
         "вложенную компоновку. Методы setContentsMargins() и setSpacing() задают "
         "внешние отступы и промежутки между элементами, addStretch() добавляет "
         "свободное пространство. Метод setLayout() закрепляет компоновку за окном.")
add_body("В разработанном приложении внешняя вертикальная компоновка QVBoxLayout "
         "содержит три горизонтальные строки. Каждая строка (QHBoxLayout) включает "
         "надпись QLabel и поле ввода QLineEdit. Под строками расположена кнопка "
         "QPushButton «Вход».")

add_h2("2.3 Сигналы и слоты")
add_body("Взаимодействие пользователя с элементами управления в Qt основано на "
         "механизме сигналов и слотов. При нажатии кнопки QPushButton испускается "
         "сигнал clicked(), который соединяется со слотом onLoginClicked() функцией "
         "connect():")
add_code_line("connect(loginButton, &QPushButton::clicked, this, &Widget::onLoginClicked);")
add_body("Слот считывает значения полей ввода, проверяет их заполненность и выводит "
         "сообщение с помощью QMessageBox. Метод trimmed() удаляет пробелы по краям "
         "строки, а isEmpty() проверяет, является ли строка пустой.")

# ----------------------- 3. Индивидуальное задание -----------------------

add_h1("3 Индивидуальное задание (вариант 1)")
add_body("Согласно варианту 1 требуется разработать окно приложения с тремя полями "
         "ввода — «Имя», «Фамилия», «Отчество» — и кнопкой «Вход». Внешний вид окна "
         "по варианту приведён на рисунке 1.")
add_figure(MEDIA / "image11.png",
           "Рисунок 1 — Внешний вид окна по варианту 1 (из методических указаний)",
           4.4)
add_body("Поля ввода должны располагаться друг под другом, надписи — слева от полей. "
         "По нажатию кнопки «Вход» необходимо проверить заполнение всех полей: если "
         "хотя бы одно поле пустое, вывести предупреждение «Заполните все поля!»; "
         "если все поля заполнены, вывести приветствие с введёнными фамилией, именем "
         "и отчеством.")

# --------------------------- 4. Реализация ---------------------------

add_h1("4 Реализация проекта")
add_body("Проект создан как приложение Qt Widgets. Состав файлов проекта и их "
         "назначение приведены в таблице 2.")
add_table(
    "Таблица 2 — Состав файлов проекта",
    ["Файл", "Назначение"],
    [
        ("lab2_variant1.pro", "Файл проекта qmake: подключает модуль widgets и перечисляет исходные файлы"),
        ("widget.h", "Объявление класса Widget: конструктор, деструктор, слот и указатели на поля ввода"),
        ("widget.cpp", "Реализация конструктора (виджеты и компоновки) и слота onLoginClicked()"),
        ("main.cpp", "Точка входа: создание QApplication и показ главного окна"),
    ],
    [4.4, 11.8],
)

add_h2("4.1 Файл проекта")
add_body("В файле lab2_variant1.pro подключается модуль widgets, задаются тип "
         "приложения и список исходных файлов. Для корректной обработки кириллицы в "
         "исходных файлах при сборке компилятором MSVC добавлен параметр /utf-8.")
add_figure(ASSETS / "code_pro.png",
           "Рисунок 2 — Скриншот файла lab2_variant1.pro",
           15.4)

add_h2("4.2 Заголовочный файл widget.h")
add_body("В заголовочном файле объявлен класс Widget — наследник QWidget. В нём "
         "объявлены конструктор, деструктор, слот onLoginClicked() и указатели на "
         "три поля ввода. Макрос Q_OBJECT необходим для работы сигналов и слотов.")
add_figure(ASSETS / "code_widget_h.png",
           "Рисунок 3 — Скриншот файла widget.h",
           15.4)

add_h2("4.3 Реализация класса Widget")
add_body("В конструкторе создаются надписи, поля ввода и кнопка. Надписи выравниваются "
         "по правому краю и получают одинаковую фиксированную ширину. Каждая пара "
         "«надпись — поле ввода» объединяется в горизонтальную компоновку QHBoxLayout, "
         "после чего все строки и кнопка добавляются в основную вертикальную "
         "компоновку QVBoxLayout. Кнопка соединяется со слотом onLoginClicked().")
add_figure(ASSETS / "code_widget_cpp_1.png",
           "Рисунок 4 — Скриншот файла widget.cpp (часть 1)",
           15.4)
add_figure(ASSETS / "code_widget_cpp_2.png",
           "Рисунок 5 — Скриншот файла widget.cpp (часть 2)",
           15.4)
add_body("Слот onLoginClicked() считывает текст из полей, удаляет пробелы по краям "
         "и проверяет заполненность. При наличии пустого поля выводится предупреждение "
         "QMessageBox::warning(), иначе — информационное сообщение "
         "QMessageBox::information() с приветствием.")
add_figure(ASSETS / "code_widget_cpp_3.png",
           "Рисунок 6 — Скриншот файла widget.cpp (часть 3)",
           15.4)

add_h2("4.4 Файл main.cpp")
add_body("Файл main.cpp содержит точку входа в программу: создаётся объект "
         "QApplication, экземпляр класса Widget, окно отображается на экране и "
         "запускается цикл обработки событий.")
add_figure(ASSETS / "code_main_cpp.png",
           "Рисунок 7 — Скриншот файла main.cpp",
           15.4)

# --------------------------- 5. Результаты ---------------------------

add_h1("5 Результаты работы")
add_body("Внешний вид разработанного окна показан на рисунке 8. "
         "Окно содержит три поля ввода с подписями «Имя», «Фамилия», "
         "«Отчество» и кнопку «Вход».")
add_figure(ASSETS / "app_window.png",
           "Рисунок 8 — Главное окно приложения",
           8.6)
add_body("При нажатии кнопки «Вход» с корректно заполненными полями выводится "
         "сообщение с приветствием (рисунок 9). Если хотя бы одно поле осталось "
         "пустым, вместо приветствия появляется предупреждение «Заполните все поля!».")
add_figure(ASSETS / "app_message.png",
           "Рисунок 9 — Сообщение, выводимое при нажатии кнопки «Вход»",
           11.0)
add_body("Таким образом, интерфейс соответствует варианту 1, а обработчик события "
         "корректно проверяет исходные данные и формирует сообщение.")

# --------------------------- 6. Вывод ---------------------------

add_h1("6 Вывод")
add_body("В ходе лабораторной работы изучены основные виджеты Qt Widgets и менеджеры "
         "компоновки, а также механизм сигналов и слотов. Разработано окно для "
         "ввода фамилии, имени и отчества по варианту 1: применены классы QLabel, "
         "QLineEdit, QPushButton, QVBoxLayout и QHBoxLayout, реализованы проверка "
         "заполнения полей и вывод приветствия через QMessageBox. Поставленная цель "
         "достигнута.")

# --------------------------- 7. Источники ---------------------------

add_h1("7 Список использованных источников")
add_numbered("1. Qt Documentation. Qt Widgets [Электронный ресурс]. — "
             "URL: https://doc.qt.io/qt-6/qtwidgets-index.html (дата обращения: 16.12.2026).")
add_numbered("2. Qt Documentation. Layout Management [Электронный ресурс]. — "
             "URL: https://doc.qt.io/qt-6/layout.html (дата обращения: 16.12.2026).")
add_numbered("3. Qt Documentation. Signals & Slots [Электронный ресурс]. — "
             "URL: https://doc.qt.io/qt-6/signalsandslots.html (дата обращения: 16.12.2026).")
add_numbered("4. Методические указания к лабораторной работе № 2 «Разработка "
             "типовых интерфейсов с помощью фреймворка Qt».")

# --------------------------- Свойства файла ---------------------------

doc.core_properties.title = "Лабораторная работа № 2. Вариант 1"
doc.core_properties.subject = "Разработка типовых интерфейсов с помощью фреймворка Qt"
doc.core_properties.keywords = "Qt, Qt Widgets, C++, лабораторная работа"
doc.core_properties.comments = "Отчёт по лабораторной работе № 2, вариант 1"

doc.save(str(OUTPUT))
print(f"Сохранено: {OUTPUT}")
