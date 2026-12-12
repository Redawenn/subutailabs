from typing import Any, Awaitable, Callable, Dict, Optional

from .config import WorkerSettings
from .container_runner import ContainerEngineRunner, EngineLogEvent, EngineStageEvent


async def execute_engine_run(
    *,
    run_id: str,
    user_id: str,
    config_payload: Dict[str, Any],
    settings: WorkerSettings,
    logger,
    on_log: Optional[Callable[[EngineLogEvent], Awaitable[None]]] = None,
    on_stage: Optional[Callable[[EngineStageEvent], Awaitable[None]]] = None,
) -> Dict[str, Any]:
    runner = ContainerEngineRunner(settings=settings, logger=logger)
    return await runner.run(
        run_id=run_id,
        user_id=user_id,
        config_payload=config_payload,
        on_log=on_log,
        on_stage=on_stage,
    )
