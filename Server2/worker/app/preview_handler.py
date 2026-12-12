"""Feature preview request handler (inside the worker process, in-process).

It is NOT a separate service: the worker process, which runs 24/7 anyway, answers
preview requests arriving over NATS core request/reply with this module. There is no
heavy work; a limited window is read with the engine's timeframe-aware loaders and the
feature plan is evaluated. The data lives on the worker host's disk (same root as the container mount).
"""

import json
import sys
from pathlib import Path
from typing import Any, Dict

# Add Server2 to the path so the engine code can be imported in-process
# (engine modules resolve as `from engine.X import ...`).
_SERVER2_ROOT = Path(__file__).resolve().parents[2]
if str(_SERVER2_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVER2_ROOT))

from engine.training.feature_plan_pipeline_runner import FeaturePlanPipelineRunner  # noqa: E402
from services.shared_contracts.preview_contracts import (  # noqa: E402
    FeaturePreviewRequestMessage,
    FeaturePreviewResponseMessage,
)


def _response_bytes(request_id: str, *, ok: bool, columns=None, rows=None, error: str = None) -> bytes:
    msg = FeaturePreviewResponseMessage(
        request_id=request_id,
        ok=ok,
        columns=list(columns or []),
        rows=list(rows or []),
        row_count=len(rows or []),
        error=error,
    )
    return msg.model_dump_json().encode("utf-8")


def handle_preview_request(raw: bytes) -> bytes:
    """Synchronous (blocking) preview computation. The worker must call this in an executor.
    Errors never leak; it always returns a valid FeaturePreviewResponseMessage."""
    request_id = ""
    try:
        payload: Dict[str, Any] = json.loads(raw.decode("utf-8"))
        req = FeaturePreviewRequestMessage(**payload)
        request_id = req.request_id
    except Exception as exc:
        return _response_bytes(request_id, ok=False, error=f"Invalid preview request: {exc}")

    try:
        runner = FeaturePlanPipelineRunner()
        columns, rows = runner.load_preview_rows(
            symbol=req.symbol,
            timeframe=req.timeframe,
            feature_plan=req.feature_plan,
            feature_columns=req.feature_columns,
            start_date=req.start_date,
            end_date=req.end_date,
            max_lookback_bars=req.max_lookback_bars,
            limit=req.limit,
        )
        return _response_bytes(req.request_id, ok=True, columns=columns, rows=rows)
    except Exception as exc:
        return _response_bytes(request_id, ok=False, error=f"Feature preview could not be computed: {exc}")
