"""Human labels and summaries for automation actions."""

from __future__ import annotations

from typing import Any

from ..core.models import ActionSpec, ActionType

ACTION_LABELS: dict[ActionType, str] = {
    ActionType.RUN_APP: "Запустить приложение",
    ActionType.OPEN_URL: "Открыть сайт",
    ActionType.SYSTEM: "Системная команда Windows",
    ActionType.APP_ACTION: "Действие приложения",
    ActionType.KEYS: "Нажать клавиши",
    ActionType.TYPE_TEXT: "Ввести текст",
    ActionType.HTTP_REQUEST: "HTTP-запрос",
    ActionType.DELAY: "Задержка",
    ActionType.CONDITION: "Условие (if/else)",
    ActionType.NOTIFY: "Уведомление",
    ActionType.SPEAK: "Озвучить текст",
    ActionType.RUN_SCENARIO: "Запустить сценарий",
    ActionType.RUN_COMMAND: "Запустить команду",
}

ACTION_HINTS: dict[ActionType, str] = {
    ActionType.RUN_APP: "Имя приложения или полный путь. Кнопка «Выбрать .exe…» открывает проводник.",
    ActionType.OPEN_URL: "Ссылка откроется в браузере по умолчанию или выбранном в настройках.",
    ActionType.SYSTEM: "Безопасные операции выполняются сразу, опасные — после подтверждения.",
    ActionType.APP_ACTION: "OBS, Discord, Яндекс Музыка, Steam или VS Code.",
    ActionType.KEYS: "Например: ctrl+alt+d. Работает поверх активного окна.",
    ActionType.TYPE_TEXT: "Текст будет введён в активное окно. Для кириллицы используется буфер обмена.",
    ActionType.HTTP_REQUEST: "GET/POST и другие методы. Ответ можно проверить условием.",
    ActionType.DELAY: "Пауза между шагами в миллисекундах.",
    ActionType.CONDITION: "Проверяет предыдущий результат. Ветки then/else задаются в JSON.",
    ActionType.NOTIFY: "Показывает уведомление в Windows и в ленте команд.",
    ActionType.SPEAK: "Озвучивает текст выбранным голосом.",
    ActionType.RUN_SCENARIO: "Вызывает другой сценарий (защита от рекурсии включена).",
    ActionType.RUN_COMMAND: "Вызывает пользовательскую команду по имени.",
}

SYSTEM_OPERATIONS: dict[str, str] = {
    "shutdown": "Выключить компьютер",
    "restart": "Перезагрузить компьютер",
    "sleep": "Спящий режим",
    "hibernate": "Гибернация",
    "lock": "Заблокировать экран",
    "empty_recycle_bin": "Очистить корзину",
    "task_manager": "Диспетчер задач",
    "explorer": "Проводник / папка",
    "settings": "Параметры Windows",
    "control_panel": "Панель управления",
    "monitor_off": "Выключить монитор",
    "screenshot": "Скриншот",
    "processes": "Список процессов",
    "kill_process": "Завершить процесс",
    "service_start": "Запустить службу",
    "service_stop": "Остановить службу",
    "volume_step": "Изменить громкость",
    "volume_set": "Установить громкость",
    "volume_get": "Текущая громкость",
    "mute": "Без звука",
}

APP_ACTIONS: dict[str, dict[str, str]] = {
    "obs": {
        "start_recording": "Начать запись",
        "stop_recording": "Остановить запись",
        "start_stream": "Начать стрим",
        "stop_stream": "Остановить стрим",
    },
    "discord": {"mute": "Микрофон (toggle)", "deafen": "Звук (toggle)"},
    "yandex_music": {
        "play_pause": "Play / Pause",
        "open": "Открыть",
        "open_and_play": "Открыть и включить",
        "search": "Поиск",
    },
    "steam": {"run_game": "Запустить игру по AppID", "search_game": "Поиск игры"},
    "vscode": {"open_project": "Открыть проект"},
}

DEFAULT_PARAMS: dict[ActionType, dict[str, Any]] = {
    ActionType.RUN_APP: {"name": ""},
    ActionType.OPEN_URL: {"url": "https://"},
    ActionType.SYSTEM: {"operation": "task_manager"},
    ActionType.APP_ACTION: {"app": "obs", "action": "start_recording"},
    ActionType.KEYS: {"keys": ["ctrl", "alt", "d"]},
    ActionType.TYPE_TEXT: {"text": ""},
    ActionType.HTTP_REQUEST: {"method": "GET", "url": "https://"},
    ActionType.DELAY: {"ms": 500},
    ActionType.CONDITION: {"expression": "last.success", "then": [], "else": []},
    ActionType.NOTIFY: {"title": "Dekstor", "message": ""},
    ActionType.SPEAK: {"text": ""},
    ActionType.RUN_SCENARIO: {"scenario_id": 0},
    ActionType.RUN_COMMAND: {"name": ""},
}


def action_summary(action: ActionSpec) -> str:
    p = action.params
    if action.type == ActionType.RUN_APP:
        return str(p.get("name") or p.get("path") or "приложение")
    if action.type == ActionType.OPEN_URL:
        return str(p.get("url", "URL"))
    if action.type == ActionType.SYSTEM:
        return SYSTEM_OPERATIONS.get(str(p.get("operation", "")), str(p.get("operation", "")))
    if action.type == ActionType.APP_ACTION:
        app = str(p.get("app", ""))
        act = APP_ACTIONS.get(app, {}).get(str(p.get("action", "")), str(p.get("action", "")))
        return f"{app}: {act}" if app else "действие приложения"
    if action.type == ActionType.KEYS:
        keys = p.get("keys", [])
        return "+".join(str(k) for k in keys) if isinstance(keys, list) else str(keys)
    if action.type == ActionType.TYPE_TEXT:
        return str(p.get("text", ""))[:60]
    if action.type == ActionType.HTTP_REQUEST:
        return f"{p.get('method', 'GET')} {p.get('url', '')}"
    if action.type == ActionType.DELAY:
        return f"{p.get('ms', 0)} мс"
    if action.type == ActionType.CONDITION:
        return str(p.get("expression") or f"{p.get('left', '')} {p.get('op', '')} {p.get('right', '')}")
    if action.type == ActionType.NOTIFY:
        return str(p.get("message", ""))[:60]
    if action.type == ActionType.SPEAK:
        return str(p.get("text", ""))[:60]
    if action.type == ActionType.RUN_SCENARIO:
        return f"ID {p.get('scenario_id', '?')}"
    if action.type == ActionType.RUN_COMMAND:
        return str(p.get("name", ""))
    return action.type.value
