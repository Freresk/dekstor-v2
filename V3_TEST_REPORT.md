# Dekstor V3 Test — отчёт о тестировании и состоянии (21.12.2026)

Ветка: `v3-ai-control` · последний коммит: `a12f262` (alpha.10).
Стабильная V2 2.13.0 не изменялась; установлена отдельно в `AppData\Local\Programs\DekstorV2`, данные V3 — в `.v3install\data`.

## Сборки

| Версия | Что вошло | Статус |
|---|---|---|
| alpha.7 | sequence, open_app, type_text/press_key, vision_click, VK /watch, local Ollama, launcher | реальный тест пользователя + видео |
| alpha.8 | routing generic click/type → V3; фикс TypeError `message`; close_app; «Сохранить» с подтверждением; launcher в установщике | собрана, не тестировалась отдельно |
| alpha.9 | COM-ввод Word/Excel + clipboard 2 с; focus fallbacks (strict, minimize/restore, AttachThreadInput) | Discord-тест пользователя 23:03–23:04 |
| alpha.10 | readback-проверка Word/Excel после COM; честное сообщение при clipboard; лог трея; close/minimize без скрытия в трей | установлена, ждёт запуска пользователем |

Автотесты: **112 passed**. Установщики alpha.9/alpha.10 опубликованы как pre-release в https://github.com/Freresk/dekstor-v2/releases .
Установленный локально exe — **alpha.10** (`.v3install\DekstorV3Test.exe`, 3.0.0.10).

## Подтверждено вживую

**Видео пользователя (alpha.7, 22:31–22:43, `C:\Users\PC\Videos\NVIDIA\Happ\Happ 2026.12.21 - 22.31.36.01.mp4`):**
- `открой ворд` → open_app, Word открыт; документ создан (старым локальным Vision).
- `открой иксэль` → open_app, Excel открыт; «Пустая книга» нажата (старым локальным Vision).
- `открой гул` → Google; `найди в поисковике майнкрафт и открой первый ссылку` → официальный сайт Minecraft.
- **VK-remote**: с телефона «Найди в поиске доктор дум и открой первый сайт» → Wikipedia «Доктор Дум» (22:43:06).
- «Танки»: Lesta Game Center открыт, кнопка «Играть» нажата; лаунчер показал свою ошибку `8003 ... ProgramData\Lesta\GameCenter\logs%`.
- Проблемы alpha.7, показанные видео: `type_text` в Word не вставил текст (ложный success); Discord-микрофон не сменился (фокус не перешёл, DSH был поверх), затем TypeError; generic-клики и «нажми кнопку играть» перехватывал старый локальный путь (последний даже открыл GTA V вместо Lesta).

**Лог alpha.9 (23:03–23:04, голос, wake word):**
- `выключи микрофон` → `discord_toggle_mic off`, success, 1.8 с; без TypeError.
- `выключи` → clarify «микрофон или наушники?».
- `выключи микрофон скотт` → `discord_toggle_mic off`, success.
- Признак успеха: strict-фокус в alpha.9 не выдал ошибку; визуально иконку Discord не проверяли. Word на alpha.9 пользователь не проверял.

**До alpha.9 (DSH-тесты, без пользовательского ввода):**
- DeepSeek/локальный планировщик, fallback; Local-only без вызова DeepSeek (ornith:9b; холодный поиск — fallback, тёплые mic/tanks 0.9–1.4 с).
- Cloud vision locate: Discord mic, Word/Excel плитки; open_app Word/Excel.
- VK `/watch` первый кадр доставлен; второй кадр VK вернул пустой photo (повторы).
- YouTube: SSL-ошибка в управляемом Chrome на этой сети (не исправлено).

## Открытые вопросы / ограничения

1. **Word/Excel type_text на alpha.10** — COM-вставка с readback или clipboard-fallback; требуется повторный тест пользователем (в DSH `GetActiveObject` недоступен, COM не проверен; clipboard 2 с также не проверен).
2. **Discord-микрофон** — нужен визуальный тест на alpha.10 (горячая клавиша после успешного фокуса).
3. **Трей/горячая клавиша**: Qt создаёт иконку (`System tray available=True`, `Tray icon shown`), но пользователь её не видит (вероятно, overflow Windows 11); `Ctrl+Alt+Shift+Space` зарегистрирована, но у пользователя не сработала. В V3-конфиге отключены `close_to_tray` и `minimize_to_tray`: закрытие окна завершает V3, сворачивание оставляет в панели задач.
4. **Танки**: блокирует ошибка самого Lesta Game Center 8003; не ошибка V3-оператора.
5. **YouTube**: SSL в управляемом Chrome на текущей сети.
6. `close_app` / подтверждение «Сохранить» / generic cloud vision_click — код и автотесты есть; на alpha.9/10 вживую не проверялись.

## Как проверять alpha.10

1. Запустить ярлык **Dekstor V3 Test** (launcher задаёт TEMP в `.v3install\data\temp`).
2. Word: `!открой Word, создай новый документ и напиши «Dekstor V3 тест»`.
   Либо: `!открой Word` → `!нажми на плитку «Новый документ» в Word` → `!введи текст «Dekstor V3 тест» в Word`.
3. Discord: `!выключи микрофон в дискорде`, затем `!включи микрофон в дискорде`.
4. Свернуть окно в панель задач (не закрывать) — VK-remote продолжит работать; закрытие завершает V3.
5. При ошибке — последние строки `.v3install\data\logs\dekstor.log` (особенно `V3 operator result`, `verification`, `Office COM`, `Windows не разрешил переключить фокус`).

## Безопасность

Классы 0–4 в `operator/policy.py`: чтение/браузер — без подтверждения; ввод текста, Discord-клавиши, `type_text` в чат, клики по рискованным подписям (удалить/отправить/оплатить/сохранить/записать/выключить/закрыть и т.п.) — подтверждение; системные/опасные клавиши и банковские/парольные/UAC-окна — запрет. `close_app` — подтверждение (класс 2). `press_key` с опасными сочетаниями — подтверждение. Скрытого fallback между DeepSeek/Local нет.
