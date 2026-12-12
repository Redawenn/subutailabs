from datetime import datetime, timezone
import re
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator


RUN_STATES = (
    "created",
    "queued",
    "running",
    "uploading_results",
    "completed",
    "failed",
    "canceled",
)
RunState = Literal[
    "created",
    "queued",
    "running",
    "uploading_results",
    "completed",
    "failed",
    "canceled",
]

RUN_EVENT_STATUSES = (
    "queued",
    "running",
    "uploading_results",
    "completed",
    "failed",
    "canceled",
)
RunEventStatus = Literal[
    "queued",
    "running",
    "uploading_results",
    "completed",
    "failed",
    "canceled",
]

RUN_EVENT_STEPS = (
    "queued",
    "worker",
    "dataset",
    "training",
    "backtest",
    "uploading_results",
    "completed",
    "failed",
    "canceled",
)
RunEventStep = Literal[
    "queued",
    "worker",
    "dataset",
    "training",
    "backtest",
    "uploading_results",
    "completed",
    "failed",
    "canceled",
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class ArtifactRef(BaseModel):
    artifact_key: str
    artifact_path: str
    artifact_type: str
    size_bytes: Optional[int] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class RunDispatchMessage(BaseModel):
    version: str = "v2"
    dispatch_id: str
    run_id: str
    user_id: str
    config_hash: str
    created_at: str


class RunErrorInfo(BaseModel):
    code: str
    message: str
    details: Dict[str, Any] = Field(default_factory=dict)


class RunEventMessage(BaseModel):
    version: str = "v2"
    event_id: str
    run_id: str
    user_id: str
    event_sequence: int = Field(ge=1)
    status: RunEventStatus
    type: str = Field(min_length=1)
    step: RunEventStep
    message: str = Field(min_length=1)
    progress_pct: Optional[int] = Field(default=None, ge=0, le=100)
    timestamp: str
    artifacts: List[ArtifactRef] = Field(default_factory=list)
    error_code: Optional[str] = None
    error_message: Optional[str] = None

    @model_validator(mode="after")
    def _validate_event_rules(self):
        requires_artifacts = self.status in {"uploading_results", "completed", "failed"}
        if requires_artifacts and not self.artifacts:
            raise ValueError("artifacts are required: uploading_results/completed/failed")
        if not requires_artifacts and self.artifacts:
            raise ValueError("artifacts may only be set on uploading_results/completed/failed events")

        if self.status == "failed":
            if not self.error_code:
                raise ValueError("error_code is required on failed events")
            if re.match(r"^WK-[A-Z]{3}-\d{3}$", str(self.error_code or "")) is None:
                raise ValueError("error_code must match the format WK-XXX-NNN")
        else:
            if self.error_code is not None:
                raise ValueError("error_code may only be sent on failed events")
            if self.error_message is not None:
                raise ValueError("error_message may only be sent on failed events")
        return self
