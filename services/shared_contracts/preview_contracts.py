"""Feature preview cross-plane contracts.

Message models carried over NATS core request/reply between the Server1 backend
(request) and the Server2 preview_service (reply). The preview service is stateless:
Server1 sends every required field in the request, and the DB is not queried.
"""

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


# NATS core request/reply subject (both planes read it from settings; this is the default).
FEATURE_PREVIEW_SUBJECT = "feature.preview.request.v1"


class FeaturePreviewRequestMessage(BaseModel):
    version: str = "v1"
    request_id: str
    user_id: str = ""
    symbol: str
    timeframe: str
    start_date: str  # DD.MM.YYYY (start of the dataset train window)
    end_date: str  # DD.MM.YYYY (end of the dataset train window)
    feature_plan: Dict[str, Any]  # canonical_plan_payload
    feature_columns: List[str] = Field(default_factory=list)
    max_lookback_bars: int = 1
    limit: int = 200


class FeaturePreviewResponseMessage(BaseModel):
    version: str = "v1"
    request_id: str
    ok: bool
    columns: List[str] = Field(default_factory=list)
    rows: List[Dict[str, Any]] = Field(default_factory=list)
    row_count: int = 0
    error: Optional[str] = None
