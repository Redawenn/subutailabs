import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

try:
    import lightgbm as lgb
except Exception as exc:
    raise ImportError(
        "lightgbm is a required dependency. Please make sure lightgbm is installed in the environment."
    ) from exc


class ArtifactPredictor:
    EPS = 1e-9

    def __init__(self, artifact_dir: Path):
        self.artifact_dir = Path(artifact_dir).resolve()
        if not self.artifact_dir.exists() or not self.artifact_dir.is_dir():
            raise ValueError(f"Model artifact directory not found: {self.artifact_dir}")

        self.feature_columns: List[str] = []
        self.target_column = "label"
        self.primary_horizon_bars = 3
        self.model_task = "regression"
        self.label_objective = ""
        self.label_output_format = "regression"
        self.class_values: List[int] = []
        self.class_mapping: Dict[str, str] = {}
        self.model_id = self.artifact_dir.name
        self.created_utc: Optional[str] = None

        self.model_ret: Optional[lgb.Booster] = None
        self.model_unc: Optional[lgb.Booster] = None
        self.model_cls: Optional[lgb.Booster] = None

        self._load()

    @staticmethod
    def _normalize_feature_list(raw: Any) -> List[str]:
        if not isinstance(raw, list):
            raise ValueError("feature_manifest.feature_columns must be a list")
        normalized: List[str] = []
        for item in raw:
            name = str(item or "").strip()
            if not name:
                continue
            if name not in normalized:
                normalized.append(name)
        if not normalized:
            raise ValueError("feature_manifest.feature_columns must not be empty")
        return normalized

    def _load_feature_manifest(self) -> Dict[str, Any]:
        manifest_path = self.artifact_dir / "feature_manifest.json"
        if not manifest_path.exists() or not manifest_path.is_file():
            raise ValueError(f"feature_manifest.json not found: {manifest_path}")

        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ValueError(f"Could not parse feature_manifest.json: {manifest_path}") from exc
        if not isinstance(payload, dict):
            raise ValueError("feature_manifest.json must be a JSON object")

        feature_columns = self._normalize_feature_list(payload.get("feature_columns"))
        primary_horizon_raw = payload.get("primary_horizon_bars")
        try:
            primary_horizon_bars = int(primary_horizon_raw) if primary_horizon_raw is not None else 3
        except Exception:
            primary_horizon_bars = 3
        if primary_horizon_bars <= 0:
            primary_horizon_bars = 3

        return {
            "feature_columns": feature_columns,
            "target_column": str(payload.get("target_column") or "label"),
            "primary_horizon_bars": int(primary_horizon_bars),
            "model_task": str(payload.get("model_task") or "regression").strip().lower(),
            "label_objective": str(payload.get("label_objective") or "").strip(),
            "label_output_format": str(payload.get("label_output_format") or "regression").strip().lower(),
            "class_values": [
                int(v)
                for v in list(payload.get("class_values") or [])
                if str(v).strip()
            ],
            "class_mapping": dict(payload.get("class_mapping") or {}),
            "model_id": str(payload.get("model_id") or "").strip(),
            "created_utc": str(payload.get("created_utc") or "").strip() or None,
        }

    @staticmethod
    def _normalized_model_feature_names(model: lgb.Booster, *, model_label: str) -> List[str]:
        names = [str(x).strip() for x in list(model.feature_name() or [])]
        if not names or any(not name for name in names):
            raise ValueError(f"{model_label} has an invalid feature_name list")
        return names

    def _load(self):
        manifest = self._load_feature_manifest()
        self.feature_columns = list(manifest["feature_columns"])
        self.target_column = str(manifest["target_column"])
        self.primary_horizon_bars = int(manifest["primary_horizon_bars"])
        self.model_task = str(manifest["model_task"] or "regression")
        self.label_objective = str(manifest["label_objective"] or "")
        self.label_output_format = str(manifest["label_output_format"] or "regression")
        self.class_values = list(manifest["class_values"] or [])
        self.class_mapping = dict(manifest["class_mapping"] or {})
        self.model_id = str(manifest["model_id"] or self.artifact_dir.name)
        self.created_utc = manifest["created_utc"]

        if self.model_task == "classification":
            model_cls_path = self.artifact_dir / "model_cls.lgb"
            if not model_cls_path.exists():
                raise ValueError(f"model_cls.lgb not found: {model_cls_path}")
            self.model_cls = lgb.Booster(model_file=str(model_cls_path))
            cls_model_features = self._normalized_model_feature_names(self.model_cls, model_label="model_cls")
            if cls_model_features != self.feature_columns:
                raise ValueError(
                    "feature_manifest.feature_columns order does not match model_cls feature_name"
                )
            return

        model_ret_path = self.artifact_dir / "model_ret.lgb"
        model_unc_path = self.artifact_dir / "model_unc.lgb"
        if not model_ret_path.exists():
            raise ValueError(f"model_ret.lgb not found: {model_ret_path}")
        if not model_unc_path.exists():
            raise ValueError(f"model_unc.lgb not found: {model_unc_path}")

        self.model_ret = lgb.Booster(model_file=str(model_ret_path))
        self.model_unc = lgb.Booster(model_file=str(model_unc_path))

        ret_model_features = self._normalized_model_feature_names(self.model_ret, model_label="model_ret")
        unc_model_features = self._normalized_model_feature_names(self.model_unc, model_label="model_unc")
        if ret_model_features != self.feature_columns:
            raise ValueError(
                "feature_manifest.feature_columns order does not match model_ret feature_name"
            )
        if unc_model_features != self.feature_columns:
            raise ValueError(
                "feature_manifest.feature_columns order does not match model_unc feature_name"
            )

    @staticmethod
    def _to_float(value: Any, default: float = 0.0) -> float:
        try:
            f = float(value)
            if np.isfinite(f):
                return f
            return float(default)
        except Exception:
            return float(default)

    def vectorize_features(self, feature_values: Dict[str, Any]) -> Tuple[np.ndarray, List[str]]:
        row = np.zeros((1, len(self.feature_columns)), dtype=np.float64)
        missing: List[str] = []

        for idx, name in enumerate(self.feature_columns):
            if name in feature_values:
                row[0, idx] = self._to_float(feature_values.get(name), default=0.0)
            else:
                missing.append(name)
                row[0, idx] = 0.0

        return row, missing

    def predict(self, feature_values: Dict[str, Any]) -> Dict[str, Any]:
        x, missing_features = self.vectorize_features(feature_values)
        if self.model_task == "classification":
            if self.model_cls is None:
                raise RuntimeError("Classification model artifact was not loaded")
            raw = np.asarray(self.model_cls.predict(x), dtype=np.float64)
            if raw.ndim == 1:
                prob_positive = float(raw[0])
                probs = np.asarray([1.0 - prob_positive, prob_positive], dtype=np.float64)
            else:
                probs = raw.reshape(raw.shape[-1])
            if not self.class_values:
                self.class_values = list(range(int(probs.shape[0])))
            class_count = min(len(self.class_values), int(probs.shape[0]))
            probs = probs[:class_count]
            class_values = self.class_values[:class_count]
            pred_idx = int(np.argmax(probs))
            predicted_class = int(class_values[pred_idx])
            return {
                "label_output_format": self.label_output_format,
                "label_objective": self.label_objective,
                "predicted_class": predicted_class,
                "class_mapping": dict(self.class_mapping),
                "class_probabilities": {
                    str(class_values[idx]): float(probs[idx])
                    for idx in range(class_count)
                },
                "target_horizon_bars": int(self.primary_horizon_bars),
                "missing_feature_count": int(len(missing_features)),
                "missing_features": missing_features,
            }

        if self.model_ret is None or self.model_unc is None:
            raise RuntimeError("Regression model artifact was not loaded")

        pred_ret_bps = float(self.model_ret.predict(x)[0])
        pred_unc_bps = float(self.model_unc.predict(x)[0])
        pred_unc_bps = float(max(pred_unc_bps, self.EPS))

        return {
            "pred_ret_bps": pred_ret_bps,
            "pred_unc_bps": pred_unc_bps,
            "target_horizon_bars": int(self.primary_horizon_bars),
            "missing_feature_count": int(len(missing_features)),
            "missing_features": missing_features,
        }
