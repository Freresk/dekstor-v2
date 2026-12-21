"""Scenario execution with recursion protection and confirmations."""

from __future__ import annotations

import logging
from typing import Any, Callable

from .actions import ActionContext, ActionExecutor, confirm_dangerous, describe_actions
from .models import ExecutionResult, Scenario, ScenarioResult, validate_actions

log = logging.getLogger(__name__)


class ScenarioService:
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
        self.command_service = None

    def register(self, scenario: Scenario) -> Scenario:
        errors = validate_actions(scenario.steps)
        if errors:
            raise ValueError("\n".join(errors))
        saved = self.store.scenarios.save(scenario)
        if self.event_bus is not None:
            self.event_bus.scenarios_changed.emit()
        return saved

    def delete(self, scenario_id: int) -> bool:
        deleted = self.store.scenarios.delete(scenario_id)
        if deleted and self.event_bus is not None:
            self.event_bus.scenarios_changed.emit()
        return deleted

    def _make_context(self) -> ActionContext:
        if self.context_factory is not None:
            context = self.context_factory()
        else:
            context = ActionContext(config_provider=self.config_provider, store=self.store, event_bus=self.event_bus)
        if self.command_service is not None:
            context.command_runner = context.command_runner or self.command_service.execute
        context.scenario_runner = context.scenario_runner or self.run_with_context
        return context

    async def run(self, scenario_id: int, values: dict[str, Any] | None = None) -> ScenarioResult:
        context = self._make_context()
        context.values.update(values or {})
        return await self.run_with_context(scenario_id, values or {}, context)

    async def run_with_context(
        self,
        scenario_id: int,
        values: dict[str, Any] | None,
        context: ActionContext,
    ) -> ScenarioResult:
        scenario = self.store.scenarios.get(int(scenario_id))
        if scenario is None:
            return ScenarioResult(
                success=False,
                message="Сценарий не найден",
                scenario_id=int(scenario_id),
                scenario_name="",
            )
        if str(scenario.id) in context.stack:
            return ScenarioResult(
                success=False,
                message="Обнаружена рекурсия сценария",
                scenario_id=scenario.id,
                scenario_name=scenario.name,
            )
        if len(context.stack) >= 20:
            return ScenarioResult(
                success=False,
                message="Превышена глубина вложенности сценариев",
                scenario_id=scenario.id,
                scenario_name=scenario.name,
            )
        errors = validate_actions(scenario.steps)
        if errors:
            return ScenarioResult(
                success=False,
                message="Сценарий содержит ошибки: " + "; ".join(errors),
                scenario_id=scenario.id,
                scenario_name=scenario.name,
            )
        if values:
            context.values.update(values)
        if self.event_bus is not None:
            self.event_bus.command_started.emit(f"Сценарий: {scenario.name}")
        log.info("Running scenario '%s': %s", scenario.name, describe_actions(scenario.steps))
        context.stack.append(str(scenario.id))
        try:
            if not await confirm_dangerous(scenario.steps, context, f"Сценарий «{scenario.name}»"):
                result = ExecutionResult(success=False, message="Действие отменено пользователем")
            else:
                result = await self.executor.execute(scenario.steps, context)
        except Exception as exc:
            log.exception("Scenario execution failed")
            result = ExecutionResult(success=False, message=f"Ошибка сценария: {exc}")
        finally:
            context.stack.pop()
        scenario_result = ScenarioResult(
            success=result.success,
            message=result.message,
            data=result.data,
            error=result.error,
            action_results=result.action_results,
            scenario_id=scenario.id,
            scenario_name=scenario.name,
        )
        if self.store.logs is not None:
            try:
                self.store.logs.add(
                    "INFO" if result.success else "ERROR",
                    f"Сценарий «{scenario.name}»: {result.message}",
                )
            except Exception:
                pass
        if self.event_bus is not None:
            self.event_bus.command_finished.emit(scenario_result.model_dump(mode="json"))
        return scenario_result


__all__ = ["ScenarioService"]
