from dataclasses import dataclass
from typing import Any, Dict, Optional

from services.shared_contracts.label_engine import compile_label_spec

try:
    from market_data_paths import timeframe_to_ms
except ModuleNotFoundError:
    from engine.market_data_paths import timeframe_to_ms


@dataclass(frozen=True)
class LabelingConfig:
    """Config-driven label generation contract.

    The label spec is timeframe-independent: the horizon is stored in canonical 5m-bar
    (minute) units. In a run, the value resolved to the target dataset timeframe arrives
    as ``resolved_horizon_bars`` and is used at runtime.
    ``bar_ms`` is also derived from the dataset timeframe, so label lookups
    always align with the dataset grid.
    """

    compiled: Dict[str, Any]
    timeframe: str = "5m"
    resolved_horizon_bars: Optional[int] = None

    @classmethod
    def from_spec(
        cls,
        label_spec: Dict[str, Any],
        *,
        timeframe: str = "5m",
        resolved_horizon_bars: Optional[int] = None,
    ) -> "LabelingConfig":
        if not isinstance(label_spec, dict):
            raise ValueError("label_spec is required and must be a dict")
        resolved = (
            int(resolved_horizon_bars) if resolved_horizon_bars is not None else None
        )
        return cls(
            compiled=compile_label_spec(label_spec),
            timeframe=str(timeframe or "5m").strip().lower(),
            resolved_horizon_bars=resolved,
        )

    @property
    def spec(self) -> Dict[str, Any]:
        return dict(self.compiled["canonical_label_spec"])

    @property
    def objective(self) -> str:
        return str(self.compiled["objective"])

    @property
    def output_format(self) -> str:
        return str(self.compiled["output_format"])

    @property
    def target_column(self) -> str:
        return str(self.compiled["target_column"])

    @property
    def bar_ms(self) -> int:
        return timeframe_to_ms(self.timeframe)

    @property
    def horizon_bars(self) -> int:
        # Runtime horizon = the value resolved to the dataset timeframe. If not given
        # (or 5m), the canonical spec value is used (the two are equal on 5m).
        if self.resolved_horizon_bars is not None:
            return int(self.resolved_horizon_bars)
        return int(self.compiled["horizon_bars"])

    @property
    def label_spec_hash(self) -> str:
        return str(self.compiled["label_spec_hash"])

    @property
    def class_mapping(self) -> Dict[str, str]:
        return dict(self.compiled.get("class_mapping") or {})

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": int(self.compiled["schema_version"]),
            "label_engine_version": str(self.compiled["label_engine_version"]),
            "label_spec_hash": self.label_spec_hash,
            "objective": self.objective,
            "output_format": self.output_format,
            "target_column": self.target_column,
            "timeframe": self.timeframe,
            "horizon_bars": self.horizon_bars,
            "class_mapping": self.class_mapping,
            "required_source_fields": list(self.compiled.get("required_source_fields") or []),
            "required_source_groups": list(self.compiled.get("required_source_groups") or []),
            "label_spec": self.spec,
        }
