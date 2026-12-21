from __future__ import annotations

from dekstor_v2.integrations.system.desktop import DesktopShortcutService


def test_desktop_shortcut_aliases(tmp_path):
    for name in ("Roblox Player.lnk", "Roblox Studio.lnk", "Steam.lnk", "Google Chrome.lnk"):
        (tmp_path / name).write_bytes(b"")
    service = DesktopShortcutService([tmp_path])
    assert service.find("роблокс")["name"] == "Roblox Player"
    assert service.find("роблокс студио")["name"] == "Roblox Studio"
    assert service.find("стим")["name"] == "Steam"
    assert service.find("хром")["name"] == "Google Chrome"
    assert service.find("неизвестная игра") is None
    assert "Roblox Player" in service.names()
