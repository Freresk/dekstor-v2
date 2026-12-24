"""Generic Steam library discovery and launch (no hard-coded CS2-only logic)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace


def _make_library(tmp_path):
    from dekstor_v2.operator import steam

    root = tmp_path / "Steam"
    second = tmp_path / "SteamLibrary"
    (root / "steamapps" / "common" / "Counter-Strike Global Offensive").mkdir(parents=True)
    (second / "steamapps" / "common" / "ProjectZomboid").mkdir(parents=True)
    (second / "steamapps" / "common" / "KSP").mkdir(parents=True)
    (root / "steamapps" / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"' + str(root).replace("\\", "\\\\") + '"\n\t}\n'
        '\t"1"\n\t{\n\t\t"path"\t\t"' + str(second).replace("\\", "\\\\") + '"\n\t}\n}\n',
        encoding="utf-8",
    )
    manifests = {
        root / "steamapps" / "appmanifest_730.acf": ("Counter-Strike 2", "Counter-Strike Global Offensive", 4),
        root / "steamapps" / "appmanifest_228980.acf": ("Steamworks Common Redistributables", "Steamworks Shared", 4),
        second / "steamapps" / "appmanifest_108600.acf": ("Project Zomboid", "ProjectZomboid", 4),
        second / "steamapps" / "appmanifest_220.acf": ("Kerbal Space Program", "KSP", 4),
        second / "steamapps" / "appmanifest_999999.acf": ("Not Installed Demo", "DemoMissing", 1),
    }
    for path, (name, install_dir, state) in manifests.items():
        path.write_text(
            f'"AppState"\n{{\n\t"appid"\t\t"{path.stem.split("_")[-1]}"\n\t"name"\t\t"{name}"\n'
            f'\t"installdir"\t\t"{install_dir}"\n\t"StateFlags"\t\t"{state}"\n}}\n',
            encoding="utf-8",
        )
    return root, second


def test_steam_library_discovers_games_from_all_libraries(tmp_path):
    from dekstor_v2.operator import steam

    root, _second = _make_library(tmp_path)
    games = steam.list_installed_games(root)
    names = [g["name"] for g in games]
    assert names == ["Counter-Strike 2", "Kerbal Space Program", "Project Zomboid"]
    assert all(g["appid"] for g in games)
    assert not any("Redistributables" in n or "Demo" in n for n in names)


def test_steam_name_matching_is_generic_and_alias_aware(tmp_path):
    from dekstor_v2.operator import steam

    root, _second = _make_library(tmp_path)
    games = steam.list_installed_games(root)
    assert steam.find_installed_game("CS2", games)["appid"] == "730"
    assert steam.find_installed_game("кс2", games)["appid"] == "730"
    assert steam.find_installed_game("контр страйк 2", games)["appid"] == "730"
    assert steam.find_installed_game("проект зомбоид", games)["appid"] == "108600"
    assert steam.find_installed_game("Зомбоид", games)["appid"] == "108600"
    assert steam.find_installed_game("Project Zomboid", games)["appid"] == "108600"
    assert steam.find_installed_game("Kerbal", games)["appid"] == "220"
    assert steam.find_installed_game("игру Kerbal Space Program", games)["appid"] == "220"
    # A game that is not installed (or is not a Steam game) is not matched.
    assert steam.find_installed_game("Мир танков", games) is None
    assert steam.find_installed_game("Неизвестная игра", games) is None


def test_steam_launch_uses_appid_url_not_hardcoded_cs2(tmp_path, monkeypatch):
    from dekstor_v2.operator import steam

    root, _second = _make_library(tmp_path)
    games = steam.list_installed_games(root)
    opened = []
    monkeypatch.setattr(steam.os, "startfile", lambda url: opened.append(url), raising=False)
    game = steam.find_installed_game("зомбоид", games)
    launched = steam.launch_steam_game(game, root)
    assert opened == ["steam://rungameid/108600"]
    assert launched["appid"] == "108600" and launched["method"] == "steam_url"


def test_steam_game_intent_is_instant_and_accepts_any_installed_game(monkeypatch):
    from dekstor_v2.operator import instant, steam

    monkeypatch.setattr(
        steam, "find_installed_game",
        lambda query: {"appid": "108600", "name": "Project Zomboid"} if query == "зомбоид" else None,
    )
    for phrase in (
        "запусти через Steam кс2",
        "открой в стиме Project Zomboid",
        "запусти Project Zomboid через Steam",
        "запусти Зомбоид",
        "запусти через Steam Kerbal Space Program",
    ):
        cmd = instant.match_instant(phrase)
        assert cmd is not None, phrase
        assert cmd.kind == "steam_launch_game", phrase
    # Existing app aliases still win over Steam lookup.
    assert instant.match_instant("открой Word").kind == "open_app"
    assert instant.match_instant("открой Steam").kind == "open_app"


def test_steam_tool_executes_generic_library_lookup(monkeypatch):
    from dekstor_v2.operator import agent as agent_mod, steam

    recorded = []
    monkeypatch.setattr(steam, "list_installed_games", lambda *a, **k: [
        {"appid": "108600", "name": "Project Zomboid", "state_flags": 4, "installdir": "ProjectZomboid"},
        {"appid": "730", "name": "Counter-Strike 2", "state_flags": 4, "installdir": "CS2"},
    ])
    monkeypatch.setattr(steam, "find_installed_game", lambda query, games=None: next(
        (g for g in (games or []) if (query.casefold() in g["name"].casefold() or query.casefold() == "зомбоид")), None
    ))
    monkeypatch.setattr(steam, "launch_steam_game", lambda game, root=None: (
        recorded.append(game["appid"]) or {"appid": game["appid"], "name": game["name"], "method": "steam_url"}
    ))
    monkeypatch.setattr(steam, "available_games_text", lambda: "Counter-Strike 2, Project Zomboid")

    cfg = SimpleNamespace(operator=SimpleNamespace(provider="deepseek", mode="manage", web_engine="google"))
    operator = agent_mod.V3Operator(config_provider=lambda: cfg, deepseek=None, ollama=None)
    ok, message, details, label = asyncio.run(
        operator._execute("steam_launch_game", {"name": "Project Zomboid"})
    )
    assert ok and "Project Zomboid" in message and details["appid"] == "108600"
    assert label == "steam.game" and recorded == ["108600"]
