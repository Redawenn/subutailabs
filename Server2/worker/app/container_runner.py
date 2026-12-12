import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Optional, Set

from .config import WorkerSettings


LOG_RESULT_PREFIX = "__SUBUTAI_RESULT__"
LOG_ERROR_PREFIX = "__SUBUTAI_ERROR__"
LOG_STAGE_PREFIX = "__SUBUTAI_STAGE__"


@dataclass(frozen=True)
class EngineLogEvent:
    level: str
    message: str
    stream: str


@dataclass(frozen=True)
class EngineStageEvent:
    step: str
    message: str
    progress_pct: Optional[int]
    payload: Dict[str, Any]


class ContainerEngineRunner:
    def __init__(self, *, settings: WorkerSettings, logger):
        self.settings = settings
        self.logger = logger

    async def run(
        self,
        *,
        run_id: str,
        user_id: str,
        config_payload: Dict[str, Any],
        on_log: Optional[Callable[[EngineLogEvent], Awaitable[None]]] = None,
        on_stage: Optional[Callable[[EngineStageEvent], Awaitable[None]]] = None,
    ) -> Dict:
        workspace = Path(self.settings.docker_host_workspace_dir).resolve()
        if not workspace.exists() or not workspace.is_dir():
            raise RuntimeError(f"Docker workspace not found: {workspace}")
        container_workspace = self.settings.docker_container_workspace_dir.rstrip("/") or "/workspace"
        container_pythonpath = f"{container_workspace}/Server2:{container_workspace}"

        config_json = json.dumps(config_payload, ensure_ascii=True)
        container_name = _build_container_name(run_id)
        await cleanup_run_containers(run_id=run_id, logger=self.logger)

        cmd = [
            "docker",
            "run",
            "--rm",
            "-i",
            "--name",
            container_name,
            "--label",
            f"subutai.run_id={run_id}",
            "--label",
            f"subutai.user_id={user_id}",
            "--label",
            "subutai.service=worker",
            "-e",
            "PYTHONUNBUFFERED=1",
            "-e",
            f"SUBUTAI_ENGINE_LOG_LEVEL={self.settings.engine_log_level}",
            "-e",
            f"LOG_LEVEL={self.settings.engine_log_level}",
            "-e",
            f"SUBUTAI_RUN_ID={run_id}",
            "-e",
            f"SUBUTAI_USER_ID={user_id}",
            "-e",
            f"PYTHONPATH={container_pythonpath}",
            "-v",
            f"{workspace}:{container_workspace}",
            "-w",
            container_workspace,
        ]

        if self.settings.docker_network:
            cmd.extend(["--network", self.settings.docker_network])
        if self.settings.docker_cpus is not None:
            cmd.extend(["--cpus", str(self.settings.docker_cpus)])
        if self.settings.docker_memory_mb is not None:
            cmd.extend(["--memory", f"{self.settings.docker_memory_mb}m"])
        if self.settings.docker_pids_limit is not None:
            cmd.extend(["--pids-limit", str(self.settings.docker_pids_limit)])

        cmd.extend(
            [
                self.settings.docker_image,
                "python",
                "-m",
                "worker.app.container_job",
            ]
        )

        self.logger.info(
            "Starting engine container - run_id=%s user_id=%s image=%s name=%s",
            run_id,
            user_id,
            self.settings.docker_image,
            container_name,
        )

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise RuntimeError("Docker not found. Is Docker Desktop running?") from exc

        summary_payload: Optional[Dict] = None
        error_payload: Optional[Dict] = None

        async def _consume(stream, stream_name: str):
            nonlocal summary_payload, error_payload
            while True:
                line = await stream.readline()
                if not line:
                    return
                text = line.decode("utf-8", errors="replace").rstrip()
                if not text:
                    continue

                if text.startswith(LOG_RESULT_PREFIX):
                    payload_raw = text[len(LOG_RESULT_PREFIX) :].strip()
                    try:
                        parsed = json.loads(payload_raw)
                    except Exception:
                        self.logger.warning("Could not parse the container result: %s", payload_raw)
                    else:
                        if isinstance(parsed, dict):
                            summary_payload = parsed
                    continue

                if text.startswith(LOG_ERROR_PREFIX):
                    payload_raw = text[len(LOG_ERROR_PREFIX) :].strip()
                    try:
                        parsed = json.loads(payload_raw)
                    except Exception:
                        parsed = {"message": payload_raw}
                    if isinstance(parsed, dict):
                        error_payload = parsed
                    continue

                if text.startswith(LOG_STAGE_PREFIX):
                    payload_raw = text[len(LOG_STAGE_PREFIX) :].strip()
                    stage_payload: Dict[str, Any] = {}
                    try:
                        parsed = json.loads(payload_raw)
                    except Exception:
                        self.logger.warning("Could not parse the container stage: %s", payload_raw)
                        if on_log is not None:
                            try:
                                await on_log(
                                    EngineLogEvent(
                                        level="warning",
                                        message=f"Invalid stage marker payload: {payload_raw}",
                                        stream=stream_name,
                                    )
                                )
                            except Exception:
                                pass
                    else:
                        if isinstance(parsed, dict):
                            stage_payload = dict(parsed)
                    if on_stage is not None and stage_payload:
                        progress_raw = stage_payload.get("progress_pct")
                        progress_pct = None
                        try:
                            if progress_raw is not None:
                                progress_pct = int(progress_raw)
                        except Exception:
                            progress_pct = None
                        stage_event = EngineStageEvent(
                            step=str(stage_payload.get("step") or "").strip().lower(),
                            message=str(stage_payload.get("message") or "").strip(),
                            progress_pct=progress_pct,
                            payload=stage_payload,
                        )
                        try:
                            await on_stage(stage_event)
                        except Exception as exc:
                            self.logger.warning("Engine stage event publish error: %s", exc)
                    continue

                log_event = EngineLogEvent(
                    level=_guess_log_level(text),
                    message=text,
                    stream=stream_name,
                )
                self.logger.info("ENGINE_LOG run_id=%s %s", run_id, text)
                if on_log is not None:
                    try:
                        await on_log(log_event)
                    except Exception as exc:
                        self.logger.warning("Engine log event publish error: %s", exc)

        stream_tasks = [
            asyncio.create_task(_consume(process.stdout, "stdout")) if process.stdout is not None else None,
            asyncio.create_task(_consume(process.stderr, "stderr")) if process.stderr is not None else None,
        ]
        stream_tasks = [task for task in stream_tasks if task is not None]

        if process.stdin is None:
            raise RuntimeError("Could not open the container stdin")
        process.stdin.write(config_json.encode("utf-8"))
        await process.stdin.drain()
        process.stdin.close()

        try:
            await asyncio.gather(*stream_tasks)
            return_code = await process.wait()
        except asyncio.CancelledError:
            await _force_remove_container(container_name=container_name)
            raise
        finally:
            for task in stream_tasks:
                if not task.done():
                    task.cancel()
            if stream_tasks:
                await asyncio.gather(*stream_tasks, return_exceptions=True)

        if return_code != 0:
            if error_payload:
                error_message = str(error_payload.get("message") or "Engine container failed")
                details = dict(error_payload)
                raise RuntimeError(
                    f"{error_message} | details={json.dumps(details, ensure_ascii=True)}"
                )
            raise RuntimeError(f"Engine container exited with a non-zero code: {return_code}")

        if summary_payload is None:
            raise RuntimeError("The engine container did not return a summary")

        return summary_payload


def _build_container_name(run_id: str) -> str:
    safe = re.sub(r"[^a-z0-9_.-]+", "-", str(run_id).lower()).strip("-")
    safe = safe or "run"
    return f"subutai-run-{safe[:40]}"


def _guess_log_level(line: str) -> str:
    lowered = line.lower()
    if " debug " in lowered or lowered.startswith("debug"):
        return "debug"
    if "[debug]" in lowered:
        return "debug"
    if " error " in lowered or lowered.startswith("error"):
        return "error"
    if "[error]" in lowered:
        return "error"
    if " warning " in lowered or lowered.startswith("warning"):
        return "warning"
    if "[warning]" in lowered:
        return "warning"
    if " critical " in lowered or lowered.startswith("critical"):
        return "critical"
    if "[critical]" in lowered:
        return "critical"
    return "info"


async def _force_remove_container(*, container_name: str):
    cmd = ["docker", "rm", "-f", container_name]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()
    except Exception:
        return


async def cleanup_run_containers(*, run_id: str, logger=None):
    targets: Set[str] = set()
    targets.add(_build_container_name(run_id))

    label = f"subutai.run_id={run_id}"
    for container_id in await _list_containers_by_label(label=label):
        if container_id:
            targets.add(container_id)

    for target in targets:
        try:
            await _force_remove_container(container_name=target)
        except Exception as exc:
            if logger is not None:
                logger.warning("Run container cleanup error: run_id=%s target=%s err=%s", run_id, target, exc)


async def _list_containers_by_label(*, label: str) -> list[str]:
    cmd = ["docker", "ps", "-aq", "--filter", f"label={label}"]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
    except Exception:
        return []

    if proc.returncode != 0:
        return []

    lines = stdout.decode("utf-8", errors="replace").splitlines()
    return [line.strip() for line in lines if line.strip()]
