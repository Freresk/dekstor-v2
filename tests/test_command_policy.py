from __future__ import annotations

from dekstor_v2.core.command_policy import is_disruptive_action


def test_disruptive_actions_require_confirmation():
    for text in (
        "закрыть окно",
        "Закрыть",
        "удалить сообщение",
        "оплатить заказ",
        "купить подписку",
        "перезагрузить компьютер",
        "выключить",
        "заблокировать экран",
        "установить программу",
        "свернуть окно",
        "выйти из приложения",
    ):
        assert is_disruptive_action(text), text


def test_routine_actions_do_not_require_confirmation():
    for text in (
        "лайк",
        "Нравится",
        "Сохранить",
        "Отправить",
        "следующее видео",
        "первое видео",
        "третья ссылка",
        "создать",
        "Подписаться",
        "Открыть",
        "Продолжить",
        "Назад",
        "Профиль",
        "поиск",
    ):
        assert not is_disruptive_action(text), text
