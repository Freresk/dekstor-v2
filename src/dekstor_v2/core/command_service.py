"""CRUD + execution service for user-created commands."""

from __future__ import annotations

import logging
from typing import Any, Callable

from .actions import ActionContext, ActionExecutor, confirm_dangerous, describe_actions
from .models import ExecutionResult, UserCommand, validate_actions

log = logging.getLogger(__name__)


class CommandService:
    def __init__(
        self,
        store,
        executor: ActionExecutor,
        config_provider: Callable[[], Any],
        event_bus=None,
        context_factory: Callable[[], ActionContext] | None = None,
    ) -> None:
        self.store = store
        self.executor = executor
        self.config_provider = config_provider
        self.event_bus = event_bus
        self.context_factory = context_factory
        self.scenario_service = None

    def register(self, command: UserCommand) -> UserCommand:
        errors = validate_actions(command.actions)
        if errors:
            raise ValueError("\n".join(errors))
        saved = self.store.commands.save(command)
        if self.event_bus is not None:
            self.event_bus.commands_changed.emit()
        return saved

    def delete(self, command_id: int) -> bool:
        deleted = self.store.commands.delete(command_id)
        if deleted and self.event_bus is not None:
            self.event_bus.commands_changed.emit()
        return deleted

    def _make_context(self) -> ActionContext:
        if self.context_factory is not None:
            context = self.context_factory()
        else:
            context = ActionContext(config_provider=self.config_provider, store=self.store, event_bus=self.event_bus)
        context.command_runner = context.command_runner or self.execute
        if self.scenario_service is not None:
            context.scenario_runner = context.scenario_runner or self.scenario_service.run_with_context
        return context

    async def execute(self, name: str, args: dict[str, Any] | None = None) -> ExecutionResult:
        command = self.store.commands.find_by_name(name)
        if command is None:
            return ExecutionResult.fail(f"Команда «{name}» не найдена")
        return await self.execute_command(command, args=args)

    async def execute_command(
        self,
        command: UserCommand,
        *,
        args: dict[str, Any] | None = None,
        context: ActionContext | None = None,
    ) -> ExecutionResult:
        errors = validate_actions(command.actions)
        if errors:
            return ExecutionResult.fail("Команда содержит ошибки: " + "; ".join(errors))
        if not command.enabled:
            return ExecutionResult.fail(f"Команда «{command.name}» отключена")
        context = context or self._make_context()
        context.values.update(args or {})
        if self.event_bus is not None:
            self.event_bus.command_started.emit(command.name)
        log.info("Executing command '%s': %s", command.name, describe_actions(command.actions))
        if not await confirm_dangerous(command.actions, context, f"Команда «{command.name}»"):
            result = ExecutionResult.fail("Действие отменено пользователем")
        else:
            try:
                result = await self.executor.execute(command.actions, context)
            except Exception as exc:
                log.exception("Command execution failed")
                result = ExecutionResult.fail(f"Ошибка выполнения команды: {exc}")
        if self.store.logs is not None:
            try:
                self.store.logs.add("INFO" if result.success else "ERROR", f"Команда «{command.name}»: {result.message}")
            except Exception:
                pass
        if self.event_bus is not None:
            self.event_bus.command_finished.emit(result.model_dump(mode="json"))
        return result
