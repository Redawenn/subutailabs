import asyncio
import json
import logging
import os
import sys
import traceback
from typing import Any, Dict

LOG_RESULT_PREFIX = "__SUBUTAI_RESULT__"
LOG_ERROR_PREFIX = "__SUBUTAI_ERROR__"


def _load_config() -> Dict[str, Any]:
    raw = sys.stdin.buffer.read().decode("utf-8", errors="strict").strip()
    if not raw:
        raise RuntimeError("A container stdin config payload is required")
    try:
        parsed = json.loads(raw)
    except Exception as exc:
        raise RuntimeError("Could not parse the container stdin config payload") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError("The container stdin config payload must be a JSON object")
    return parsed


async def _run() -> int:
    log_level_raw = os.getenv("SUBUTAI_ENGINE_LOG_LEVEL", "DEBUG").strip().upper()
    level = getattr(logging, log_level_raw, logging.DEBUG)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
        force=True,
    )
    logger = logging.getLogger("engine-container")

    config = _load_config()
    try:
        from engine.main import run_once
    except ModuleNotFoundError as exc:
        raise RuntimeError("Could not import engine.main.run_once inside the container") from exc

    try:
        summary = await run_once(config=config, logger=logger)
    except Exception as exc:
        payload = {
            "type": type(exc).__name__,
            "message": str(exc),
            "traceback": traceback.format_exc(limit=40),
        }
        print(f"{LOG_ERROR_PREFIX}{json.dumps(payload, ensure_ascii=True)}", flush=True)
        return 1

    print(f"{LOG_RESULT_PREFIX}{json.dumps(summary, ensure_ascii=True)}", flush=True)
    return 0


if __name__ == "__main__":
    try:
        exit_code = asyncio.run(_run())
    except Exception as exc:
        payload = {
            "type": type(exc).__name__,
            "message": str(exc),
            "traceback": traceback.format_exc(limit=40),
        }
        print(f"{LOG_ERROR_PREFIX}{json.dumps(payload, ensure_ascii=True)}", flush=True)
        raise SystemExit(1)
    raise SystemExit(int(exit_code))
