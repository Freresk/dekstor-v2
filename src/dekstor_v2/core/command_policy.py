"""Risk policy for user confirmations.

Routine commands (typing, liking, opening a link/app, search, Vision clicks)
run without a modal confirmation.  Only actions that can interfere with the
user's computer session or are hard to undo require confirmation.
"""

from __future__ import annotations

import re

# Keep this list about *computer/window/system* impact (plus money operations,
# which are always worth an explicit confirmation).  Words like "отправить",
# "сохранить", "лайк", "создать", "следующее", "первое" are intentionally not
# here: they are normal requested actions.
_DISRUPTIVE = re.compile(
    r"(?iu)\b(?:"
    r"закры(?:ть|вай|вается|тие|т)|закро(?:й|ю|ем|йте)|закрыт\w*|"
    r"close(?:d|s|ing)?|"
    r"заверш(?:ить|и|ать|ение)|finish|exit|quit|"
    r"выход|выйти|выхожу|log\s*out|sign\s*out|"
    r"сверн(?:уть|и|ётся|ется|у|ул)|minimi[sz]e|"
    r"удал(?:ить|и|ять|ение|яется|яются)|delete|remove|uninstall|"
    r"установ(?:ить|и|ка|ку|ки)|install|"
    r"форматир(?:овать|ование|уй)|format|"
    r"сброс(?:ить|а|ить)|reset|"
    r"перезагруз(?:ить|ка|и)|restart|reboot|"
    r"выключ(?:ить|ение|и|у)|shutdown|shut\s*down|power\s*off|"
    r"спящ(?:ий|его|ем)|усып(?:ить|и)|sleep|гиберн(?:ация|ацию|ация)|hibernate|"
    r"за?блокир(?:овать|овка|уй|уйте)|lock|"
    r"оплат(?:ить|и|а|у)|pay(?:ment)?|куп(?:ить|лю|лю)|buy|purchase|"
    r"оформ(?:ить|ление|ляю)\s+(?:заказ|покупк|подписк)|checkout|"
    r"отмен(?:ить|и)\s+(?:заказ|покупк|подписк)|cancel\s+(?:order|subscription)|"
    r"убить|kill|"
    r"завершить\s+процесс"
    r")\b",
)


def is_disruptive_action(text: str) -> bool:
    """True when a click/vision description can close/change the computer session."""
    return bool(_DISRUPTIVE.search((text or "").casefold()))
