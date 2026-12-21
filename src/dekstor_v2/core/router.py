"""Command Router: built-in → user command → scenario → AI chat."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from ..nlp.normalizer import phrase_matches, split_triggers, strip_wake_word
from ..nlp.parser import match_builtin
from .builtin import BuiltinService
from .command_plan import is_desktop_title
from .command_service import CommandService
from .models import ExecutionResult, RouteKind, RouteResult, TriggerType
from .scenario_service import ScenarioService

log = logging.getLogger(__name__)

ConfirmCallback = Callable[[str, str], Awaitable[bool]]


class CommandRouter:
    def __init__(
        self,
        store,
        builtin: BuiltinService,
        commands: CommandService,
        scenarios: ScenarioService,
        config_provider: Callable[[], Any],
        event_bus=None,
        confirm: ConfirmCallback | None = None,
    ) -> None:
        self.store = store
        self.builtin = builtin
        self.commands = commands
        self.scenarios = scenarios
        self.config_provider = config_provider
        self.event_bus = event_bus
        self.confirm = confirm

    def app_aliases(self) -> list[str]:
        values: list[str] = []
        try:
            values.extend(self.builtin.apps.all_aliases())
        except Exception:
            pass
        return values

    def site_aliases(self) -> list[str]:
        try:
            return self.builtin.sites.aliases()
        except Exception:
            return []

    async def route_text(self, text: str, source: str = "text", target_window: str = "") -> RouteResult:
        original = (text or "").strip()
        if not original:
            return RouteResult(kind=RouteKind.NONE, text="")
        config = self.config_provider()
        cleaned, had_wake = strip_wake_word(original, config.voice.wake_words)
        if not cleaned:
            return RouteResult(kind=RouteKind.NONE, text="", command_name="wake")

        intent = match_builtin(
            cleaned,
            self.app_aliases(),
            self.site_aliases(),
            voice_command=source == "voice_command",
        )
        if intent is not None:
            # Give UI Automation commands the window the user was actually
            # working in, not necessarily whatever happens to be foreground
            # after the confirmation dialog.  Desktop-title targets are left
            # alone so the shortcut fallback for "нажми кнопку роблокс" works.
            if (
                intent.name == "automation"
                and target_window
                and not is_desktop_title(target_window)
                and not intent.args.get("window")
                and str(intent.args.get("action", "")) in {"click", "type", "read"}
            ):
                intent.args["window"] = target_window
            # Remote commands never skip confirmation for a dangerous action,
            # even if the local "confirm dangerous" switch is disabled.
            if intent.dangerous and (config.general.confirm_dangerous or source == "remote"):
                confirmed = await self._confirm("Dekstor", intent.confirmation or "Подтвердите действие")
                if not confirmed:
                    result = ExecutionResult.fail("Действие отменено пользователем")
                    return RouteResult(
                        kind=RouteKind.BUILTIN,
                        text=cleaned,
                        command_name=intent.name,
                        result=result,
                    )
            result = await self.builtin.execute(intent)
            self._log_result(f"Встроенная команда: {intent.name}", result)
            return RouteResult(
                kind=RouteKind.BUILTIN,
                text=cleaned,
                command_name=intent.name,
                result=result,
            )

        # User commands have priority over scenarios with the same phrase.
        for command in self.store.commands.list(enabled_only=True):
            if command.trigger_type != TriggerType.PHRASE:
                continue
            if any(phrase_matches(cleaned, phrase) for phrase in split_triggers(command.trigger_value)):
                result = await self.commands.execute_command(command)
                return RouteResult(
                    kind=RouteKind.COMMAND,
                    text=cleaned,
                    command_name=command.name,
                    result=result,
                )

        for scenario in self.store.scenarios.list(enabled_only=True):
            if scenario.trigger.type != TriggerType.PHRASE:
                continue
            if any(phrase_matches(cleaned, phrase) for phrase in split_triggers(scenario.trigger.value)):
                result = await self.scenarios.run(scenario.id or 0)
                return RouteResult(
                    kind=RouteKind.SCENARIO,
                    text=cleaned,
                    command_name=scenario.name,
                    result=result,
                    scenario_id=scenario.id,
                )

        # Wake word or any unmatched textual request goes to the AI assistant.
        return RouteResult(kind=RouteKind.AI, text=cleaned, command_name="ai")

    async def _confirm(self, title: str, text: str) -> bool:
        if self.confirm is None:
            return False
        return await self.confirm(title, text)

    def _log_result(self, prefix: str, result: ExecutionResult) -> None:
        if self.event_bus is not None:
            self.event_bus.command_finished.emit(result.model_dump(mode="json"))
        try:
            self.store.logs.add("INFO" if result.success else "ERROR", f"{prefix}: {result.message}")
        except Exception:
            log.debug("Log write failed", exc_info=True)

    # ------------------------------------------------------------------
    # Non-phrase triggers (hotkeys / scheduler / app start).
    # ------------------------------------------------------------------
    def hotkey_targets(self) -> list[tuple[str, str, Any]]:
        """Return ``(kind, combo, object)`` for enabled hotkey triggers."""
        targets: list[tuple[str, str, Any]] = []
        for command in self.store.commands.list(enabled_only=True):
            if command.trigger_type == TriggerType.HOTKEY and command.trigger_value.strip():
                targets.append(("command", command.trigger_value.strip(), command))
        for scenario in self.store.scenarios.list(enabled_only=True):
            if scenario.trigger.type == TriggerType.HOTKEY and (scenario.trigger.hotkey or "").strip():
                targets.append(("scenario", str(scenario.trigger.hotkey).strip(), scenario))
        return targets

    def schedule_targets(self) -> list[tuple[str, Any]]:
        targets: list[tuple[str, Any]] = []
        for command in self.store.commands.list(enabled_only=True):
            if command.trigger_type == TriggerType.SCHEDULE and command.trigger_value.strip():
                targets.append(("command", command))
        for scenario in self.store.scenarios.list(enabled_only=True):
            if scenario.trigger.type == TriggerType.SCHEDULE and (scenario.trigger.cron or "").strip():
                targets.append(("scenario", scenario))
        return targets

    def startup_targets(self) -> list[tuple[str, Any]]:
        targets: list[tuple[str, Any]] = []
        for command in self.store.commands.list(enabled_only=True):
            if command.trigger_type == TriggerType.APP_START:
                targets.append(("command", command))
        for scenario in self.store.scenarios.list(enabled_only=True):
            if scenario.trigger.type == TriggerType.APP_START or (
                scenario.trigger.type == TriggerType.EVENT
                and (scenario.trigger.event or scenario.trigger.value).strip().casefold() == "startup"
            ):
                targets.append(("scenario", scenario))
        return targets
