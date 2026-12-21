from __future__ import annotations

from dekstor_v2.nlp.normalizer import normalize, phrase_matches, split_triggers, strip_wake_word
from dekstor_v2.nlp.parser import match_builtin


APPS = [
    "steam", "стим", "telegram", "телеграм", "vscode", "discord", "chrome", "хром",
    "яндекс музыка", "музыка", "стем",
    "кэсс два", "контр страйк два", "каэс гоу", "проджект сам будет",
]
SITES = ["youtube", "ютуб", "google", "гугл", "github", "гитхаб", "vk", "вк", "яндекс"]


def test_multiple_trigger_phrases():
    assert split_triggers("танки; открой танки") == ["танки", "открой танки"]
    assert split_triggers("работа | начни работу") == ["работа", "начни работу"]


def test_normalization_and_wake_word():
    assert normalize("  ДЕКСТОР,   открой Ёлку! ") == "декстор открой елку"
    text, wake = strip_wake_word("Декстор, открой ютуб", ["декстор", "дек"])
    assert wake is True
    assert text == "открой ютуб"
    text, wake = strip_wake_word("Декстер, открой стим", ["декстор", "декстер", "дек"])
    assert wake is True
    assert text == "открой стим"
    text, wake = strip_wake_word(
        "декстера открой с тим",
        ["декстор", "декстер", "декстера", "дек"],
    )
    assert wake is True
    assert text == "открой стим"

    for raw in ("открой с тим", "открой с тем", "открой стиам"):
        assert normalize(raw) == "открой стим"
    assert normalize("открой ю туп") == "открой ютуб"
    assert normalize("открой гуголь") == "открой гугл"
    assert normalize("открой телеграмм") == "открой телеграм"
    assert phrase_matches("Работа, пожалуйста", "работа") is True
    assert phrase_matches("работа", "работа") is True
    assert phrase_matches("работает", "работа") is False
    assert phrase_matches("работа утро", "работа") is True


def test_open_site_app_and_search():
    intent = match_builtin("открой ютуб", APPS, SITES)
    assert intent is not None and intent.name == "site"
    assert intent.args["name"] in {"youtube", "ютуб"}

    intent = match_builtin("запусти стим", APPS, SITES)
    assert intent is not None and intent.name == "run_app"
    assert intent.args["name"] in {"steam", "стим"}

    intent = match_builtin("открой стим", APPS, SITES)
    assert intent is not None and intent.name == "run_app"
    assert intent.args["name"] in {"steam", "стим"}
    intent = match_builtin("открой стем", APPS, SITES)
    assert intent is not None and intent.name == "run_app"
    assert intent.args["name"] in {"steam", "стим", "стем"}

    # Vosk splits "стим" into "с тим"; normalize() must repair it.
    intent = match_builtin("открой с тим", APPS, SITES)
    assert intent is not None and intent.name == "run_app"
    assert intent.args["name"] in {"steam", "стим"}

    for phrase, expected in (
        ("открой кэсс два", "кэсс два"),
        ("открой контр страйк два", "контр страйк два"),
        ("открой каэс гоу", "каэс гоу"),
        ("открой проджект сам будет", "проджект сам будет"),
    ):
        intent = match_builtin(phrase, APPS, SITES)
        assert intent is not None and intent.name == "run_app", phrase
        assert intent.args["name"] == expected

    intent = match_builtin("открой телеграм веб", APPS, [*SITES, "телеграм веб"])
    assert intent is not None and intent.name == "site"
    assert intent.args["name"] == "телеграм веб"

    intent = match_builtin("открой яндекс музыку", APPS, SITES)
    assert intent is not None and intent.name == "run_app"
    assert intent.args["name"] == "яндекс музыка"

    intent = match_builtin("открой яндекс", APPS, SITES)
    assert intent is not None and intent.name == "site"
    assert intent.args["name"] == "яндекс"

    intent = match_builtin("открой дипсик", APPS, [*SITES, "дипсик"])
    assert intent is not None and intent.name == "site"
    assert intent.args["name"] == "дипсик"

    for phrase, expected in (
        ("открой ю туп", "ютуб"),
        ("открой гуголь", "гугл"),
        ("открой телеграмм", "телеграм"),
    ):
        intent = match_builtin(phrase, APPS, SITES)
        assert intent is not None, phrase
        assert intent.args["name"] == expected

    for phrase, query in (
        ("найди в поиске доктор дум", "доктор дум"),
        ("найди поиске доктор дум", "доктор дум"),
        ("найди поисковике доктор дум", "доктор дум"),
        ("найди в гугле доктор дум", "доктор дум"),
        ("введи в поисковик доктор дум смотреть", "доктор дум смотреть"),
    ):
        intent = match_builtin(phrase, APPS, SITES)
        assert intent is not None and intent.name == "search", phrase
        assert intent.args["query"] == query

    intent = match_builtin("найди в ютубе котиков", APPS, SITES)
    assert intent is not None and intent.name == "search"
    assert intent.args["site"] in {"youtube", "ютуб"}
    assert intent.args["query"] == "котиков"

    intent = match_builtin("загугли погоду", APPS, SITES)
    assert intent is not None and intent.args["site"] in {"Google", "гугл"}


def test_video_navigation_is_local_and_uses_next_or_previous():
    for phrase, expected in (
        ("включи следующее видео", "следующее видео"),
        ("открой следующее видео", "следующее видео"),
        ("нажми кнопку следующее видео", "следующее видео"),
        ("переключи на следующее видео", "следующее видео"),
        ("следующий ролик", "следующее видео"),
        ("включи предыдущее видео", "предыдущее видео"),
        ("предыдущий ролик", "предыдущее видео"),
    ):
        intent = match_builtin(phrase, APPS, SITES)
        assert intent is not None and intent.name == "automation", phrase
        assert intent.args["action"] == "click", phrase
        assert intent.args["name"] == expected, phrase
        assert intent.dangerous is False, phrase


def test_close_window_and_tab_are_local_confirmed_actions():
    for phrase, expected in (
        ("закрой окно", "закрыть окно"),
        ("закрыть окно", "закрыть окно"),
        ("закрой активное окно", "закрыть окно"),
        ("закрой это окно", "закрыть окно"),
        ("закрой приложение", "закрыть окно"),
        ("нажми кнопку закрыть окно", "закрыть окно"),
        ("закрой вкладку", "закрыть вкладку"),
        ("закрыть текущую вкладку", "закрыть вкладку"),
    ):
        intent = match_builtin(phrase, APPS, SITES)
        assert intent is not None and intent.name == "automation", phrase
        assert intent.args["action"] == "click", phrase
        assert intent.args["name"] == expected, phrase
        assert intent.dangerous is True, phrase
        assert intent.confirmation, phrase


def test_system_intents_and_confirmation():
    intent = match_builtin("выключи компьютер", APPS, SITES)
    assert intent is not None
    assert intent.name == "system"
    assert intent.args["operation"] == "shutdown"
    assert intent.dangerous is True
    assert "Выключить" in intent.confirmation

    music = match_builtin("включи музыку", APPS, SITES)
    assert music is not None and music.name == "app_action"
    assert music.args["app"] == "yandex_music"
    assert music.args["action"] == "open_and_play"

    for phrase in ("следующий трек", "следующая песня", "следующая музыка"):
        intent = match_builtin(phrase, APPS, SITES)
        assert intent is not None and intent.name == "app_action", phrase
        assert intent.args["action"] == "next"
    for phrase in ("предыдущий трек", "предыдущая песня"):
        intent = match_builtin(phrase, APPS, SITES)
        assert intent is not None and intent.name == "app_action", phrase
        assert intent.args["action"] == "previous"
    for phrase in ("пауза", "продолжи", "продолжи музыку"):
        intent = match_builtin(phrase, APPS, SITES)
        assert intent is not None and intent.name == "app_action", phrase
        assert intent.args["action"] == "play_pause"

    for phrase in (
        "сделай громкость на 40 процентов",
        "установи громкость 40%",
        "поставь звук на 40",
        "громкость на 40 процентов",
        "громкость сорок",
        "сделай громкость на сорок процентов",
        "поставь громкость на сорок пять процентов",
    ):
        intent = match_builtin(phrase, APPS, SITES)
        assert intent is not None and intent.name == "system", phrase
        assert intent.args["operation"] == "volume_set"
        assert intent.args["value"] in {0.4, 0.45}
    intent = match_builtin("сделай громче на десять процентов", APPS, SITES)
    assert intent is not None and intent.args["delta"] == 0.1
    intent = match_builtin("сделай громче на 20 процентов", APPS, SITES)
    assert intent is not None and intent.args == {"operation": "volume_step", "delta": 0.2}
    intent = match_builtin("сделай тише на 15 процентов", APPS, SITES)
    assert intent is not None and intent.args["delta"] == -0.15

    intent = match_builtin("что играет", APPS, SITES)
    assert intent is not None and intent.args["action"] == "status"

    intent = match_builtin("найди файл Dekstor", APPS, SITES)
    assert intent is not None and intent.name == "file_search"
    assert intent.args["mode"] == "name"
    intent = match_builtin("найди в файлах Dekstor", APPS, SITES)
    assert intent is not None and intent.name == "file_search"
    assert intent.args["mode"] == "content"

    intent = match_builtin("активируй окно Chrome", APPS, SITES)
    assert intent is not None and intent.name == "automation"
    assert intent.args["action"] == "focus"
    intent = match_builtin("прочитай окно", APPS, SITES)
    assert intent is not None and intent.args["action"] == "read"

    for phrase in ("введи текст Привет", "веди текст Привет", "в веди Привет"):
        intent = match_builtin(phrase, APPS, SITES)
        assert intent is not None and intent.name == "automation", phrase
        assert intent.args["action"] == "type"
        assert intent.args["text"] == "привет"

    for phrase in ("нажми кнопку сохранить", "нажми на кнопку сохранить", "нажми сохранить"):
        intent = match_builtin(phrase, APPS, SITES)
        assert intent is not None and intent.name == "automation", phrase
        assert intent.args["action"] == "click"
        assert intent.args["name"] == "сохранить"
        assert intent.dangerous is False
    for phrase in ("нажми кнопку лайк", "нажми кнопку следующее видео", "нажми кнопку создать"):
        intent = match_builtin(phrase, APPS, SITES)
        assert intent is not None and intent.dangerous is False, phrase
    for phrase in ("нажми кнопку закрыть", "нажми кнопку удалить", "нажми кнопку оплатить"):
        intent = match_builtin(phrase, APPS, SITES)
        assert intent is not None and intent.dangerous is True, phrase

    for phrase in (
        "введите текст привет",
        "в виде текст привет",
        "увидеть текст привет",
        "уведи текст привет",
        "вставь текст привет",
        "напечатай текст привет",
        "в своей в виде текст привет",
    ):
        intent = match_builtin(phrase, APPS, SITES)
        assert intent is not None and intent.name == "automation", phrase
        assert intent.args["action"] == "type"
        assert intent.args["text"] == "привет"
        assert intent.args["send"] is False
    for phrase in ("напиши привет", "напиши текст привет", "набери привет"):
        intent = match_builtin(phrase, APPS, SITES, voice_command=True)
        assert intent is not None and intent.name == "automation", phrase
        assert intent.args["action"] == "type"
        assert intent.args["text"] == "привет"
    assert match_builtin("напиши стих", APPS, SITES) is None

    intent = match_builtin("введи текст привет и отправь", APPS, SITES)
    assert intent is not None and intent.args["text"] == "привет"
    assert intent.args["send"] is True
    intent = match_builtin("напиши привет и отправь", APPS, SITES, voice_command=True)
    assert intent is not None and intent.args["text"] == "привет"
    assert intent.args["send"] is True

    music = match_builtin("поставь музыку на паузу", APPS, SITES)
    assert music is not None and music.args["action"] == "play_pause"

    intent = match_builtin("сделай скриншот активного окна", APPS, SITES)
    assert intent is not None
    assert intent.args["operation"] == "screenshot"
    assert intent.args["mode"] == "window"

    intent = match_builtin("громкость 40", APPS, SITES)
    assert intent is not None
    assert intent.args["operation"] == "volume_set"
    assert intent.args["value"] == 0.4


def test_unknown_falls_through():
    assert match_builtin("расскажи шутку", APPS, SITES) is None
