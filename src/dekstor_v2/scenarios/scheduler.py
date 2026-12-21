"""APScheduler integration for cron-based scenarios."""

from __future__ import annotations

import logging
from typing import Any, Callable

log = logging.getLogger(__name__)


class ScenarioScheduler:
    def __init__(
        self,
        router,
        scenario_service,
        config_provider: Callable[[], Any],
        runtime,
        event_bus=None,
        command_service=None,
    ) -> None:
        self.router = router
        self.scenario_service = scenario_service
        self.command_service = command_service
        self.config_provider = config_provider
        self.runtime = runtime
        self.event_bus = event_bus
        self._scheduler = None
        self._started = False

    @property
    def available(self) -> bool:
        try:
            import apscheduler  # noqa: F401

            return True
        except ImportError:
            return False

    @staticmethod
    def _timezone() -> str:
        try:
            from tzlocal import get_localzone_name

            return get_localzone_name()
        except Exception:
            return "Europe/Moscow"

    def start(self) -> bool:
        if self._started:
            return True
        try:
            from apscheduler.schedulers.asyncio import AsyncIOScheduler
        except ImportError:
            log.warning("APScheduler не установлен; расписания отключены")
            if self.event_bus is not None:
                self.event_bus.info.emit("APScheduler не установлен — расписания недоступны.")
            return False
        try:
            self._scheduler = AsyncIOScheduler(event_loop=self.runtime.loop, timezone=self._timezone())
            log.debug("AsyncIOScheduler constructed")
            self._scheduler.start()
            log.debug("AsyncIOScheduler started")
            self._started = True
            self.reload()
            self._run_startup_scenarios()
            return True
        except Exception as exc:
            log.exception("Scheduler start failed: %s", exc)
            if self.event_bus is not None:
                self.event_bus.error.emit(f"Планировщик не запущен: {exc}")
            return False

    def _run_startup_scenarios(self) -> None:
        for kind, target in self.router.startup_targets():
            if kind == "scenario" and target.id is not None:
                self.runtime.submit(self._run_scenario(target.id, target.name))
            elif kind == "command" and self.command_service is not None:
                self.runtime.submit(self._run_command(target.name))

    async def _run_scenario(self, scenario_id: int, name: str) -> None:
        try:
            await self.scenario_service.run(scenario_id)
        except Exception as exc:
            log.exception("Scheduled scenario '%s' failed", name)
            if self.event_bus is not None:
                self.event_bus.error.emit(f"Сценарий «{name}»: {exc}")

    async def _run_command(self, name: str) -> None:
        if self.command_service is None:
            return
        try:
            await self.command_service.execute(name)
        except Exception as exc:
            log.exception("Scheduled command '%s' failed", name)
            if self.event_bus is not None:
                self.event_bus.error.emit(f"Команда «{name}»: {exc}")

    def reload(self) -> None:
        if not self._started or self._scheduler is None:
            return
        try:
            from apscheduler.triggers.cron import CronTrigger
        except ImportError:
            return
        for job in list(self._scheduler.get_jobs()):
            job.remove()
        for kind, target in self.router.schedule_targets():
            if kind == "scenario":
                if target.id is None:
                    continue
                cron = (target.trigger.cron or "").strip()
                name = target.name
                job_id = f"scenario-{target.id}"
                job_func = self._run_scenario
                job_args = [target.id, name]
            else:
                cron = (target.trigger_value or "").strip()
                name = target.name
                job_id = f"command-{target.id}"
                job_func = self._run_command
                job_args = [target.name]
            if not cron:
                continue
            try:
                trigger = CronTrigger.from_crontab(cron, timezone=self._timezone())
                self._scheduler.add_job(
                    job_func,
                    trigger=trigger,
                    args=job_args,
                    id=job_id,
                    name=name,
                    replace_existing=True,
                    coalesce=True,
                    max_instances=1,
                    misfire_grace_time=120,
                )
            except Exception as exc:
                log.error("Invalid cron for %s: %s", name, exc)
                if self.event_bus is not None:
                    self.event_bus.error.emit(f"Расписание «{name}»: {exc}")

    def shutdown(self) -> None:
        if self._scheduler is not None:
            try:
                self._scheduler.shutdown(wait=False)
            except Exception:
                pass
        self._started = False
        self._scheduler = None
