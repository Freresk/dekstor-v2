"""First-run content: useful sites and a library of ready-made scenarios."""

from __future__ import annotations

DEFAULT_SITES: list[dict[str, object]] = [
    {
        "name": "YouTube",
        "url": "https://www.youtube.com",
        "aliases": ["ютуб", "youtube", "ютьюб"],
        "search_url": "https://www.youtube.com/results?search_query={query}",
    },
    {
        "name": "Google",
        "url": "https://www.google.com",
        "aliases": ["гугл", "google"],
        "search_url": "https://www.google.com/search?q={query}",
    },
    {
        "name": "Яндекс",
        "url": "https://ya.ru",
        "aliases": ["яндекс", "yandex"],
        "search_url": "https://yandex.ru/search/?text={query}",
    },
    {
        "name": "Яндекс Музыка",
        "url": "https://music.yandex.ru",
        "aliases": ["яндекс музыка", "яндекс музыке", "yandex music", "музыка"],
        "search_url": "https://music.yandex.ru/search?text={query}",
    },
    {
        "name": "DeepSeek",
        "url": "https://chat.deepseek.com",
        "aliases": ["дипсик", "дип сик", "deepseek", "дипсик чат"],
        "search_url": "",
    },
    {
        "name": "GitHub",
        "url": "https://github.com",
        "aliases": ["гитхаб", "github"],
        "search_url": "https://github.com/search?q={query}",
    },
    {
        "name": "VK",
        "url": "https://vk.com",
        "aliases": ["вк", "вконтакте", "vk"],
        "search_url": "https://vk.com/search?c[q]={query}",
    },
    {
        "name": "Telegram Web",
        "url": "https://web.telegram.org",
        "aliases": ["телеграм веб", "telegram web", "тг веб"],
        "search_url": "",
    },
    {
        "name": "Discord Web",
        "url": "https://discord.com/app",
        "aliases": ["дискорд веб", "discord web"],
        "search_url": "",
    },
    {
        "name": "Gmail",
        "url": "https://mail.google.com",
        "aliases": ["гмейл", "gmail", "почта"],
        "search_url": "",
    },
    {
        "name": "Twitch",
        "url": "https://www.twitch.tv",
        "aliases": ["твич", "twitch"],
        "search_url": "https://www.twitch.tv/search?term={query}",
    },
    {
        "name": "Steam",
        "url": "https://store.steampowered.com",
        "aliases": ["стим", "steam"],
        "search_url": "https://store.steampowered.com/search/?term={query}",
    },
    {
        "name": "Habr",
        "url": "https://habr.com/ru/",
        "aliases": ["хабр", "habr"],
        "search_url": "https://habr.com/ru/search/?q={query}",
    },
    {
        "name": "Wikipedia",
        "url": "https://ru.wikipedia.org",
        "aliases": ["википедия", "wikipedia", "вики"],
        "search_url": "https://ru.wikipedia.org/w/index.php?search={query}",
    },
]


# These are templates, not active automations: enabled=False until the user
# reviews and enables them in the scenario builder.
DEFAULT_SCENARIOS: list[dict[str, object]] = [
    {
        "name": "Работа",
        "description": "Открывает VS Code и Notion. Включите, если хотите вызывать сценарий фразой «работа».",
        "trigger": {"type": "phrase", "value": "работа"},
        "steps": [
            {"type": "run_app", "params": {"name": "vscode"}},
            {"type": "delay", "params": {"ms": 1200}},
            {"type": "open_url", "params": {"url": "https://www.notion.so"}},
        ],
        "enabled": False,
    },
    {
        "name": "Утро",
        "description": "Погода, почта и короткое приветствие.",
        "trigger": {"type": "phrase", "value": "доброе утро"},
        "steps": [
            {"type": "open_url", "params": {"url": "https://yandex.ru/pogoda"}},
            {"type": "delay", "params": {"ms": 800}},
            {"type": "open_url", "params": {"url": "https://mail.google.com"}},
            {"type": "speak", "params": {"text": "Доброе утро. Рабочий стол готов."}},
        ],
        "enabled": False,
    },
    {
        "name": "Игры",
        "description": "Steam и Discord одной фразой.",
        "trigger": {"type": "phrase", "value": "игры"},
        "steps": [
            {"type": "run_app", "params": {"name": "steam"}},
            {"type": "delay", "params": {"ms": 1500}},
            {"type": "run_app", "params": {"name": "discord"}},
        ],
        "enabled": False,
    },
    {
        "name": "Ночь",
        "description": "Спокойное завершение дня без опасных системных действий.",
        "trigger": {"type": "phrase", "value": "ночь"},
        "steps": [
            {"type": "open_url", "params": {"url": "https://www.youtube.com"}},
            {"type": "notify", "params": {"title": "Dekstor", "message": "Хорошего вечера!"}},
            {"type": "speak", "params": {"text": "Хорошего вечера. Не забудьте сохранить работу."}},
        ],
        "enabled": False,
    },
]
