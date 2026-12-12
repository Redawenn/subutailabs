from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

try:
    from settings import DEFAULT_DATASET_ARTIFACT_ROOT, DEFAULT_MODEL_ARTIFACT_ROOT
    from logging_runtime import get_logger
except ModuleNotFoundError:
    from engine.settings import DEFAULT_DATASET_ARTIFACT_ROOT, DEFAULT_MODEL_ARTIFACT_ROOT
    from engine.logging_runtime import get_logger

try:
    from shared.feature_spec import TRAIN_ABLATION_EXCLUDE_FEATURES_5M
except ModuleNotFoundError:
    from engine.shared.feature_spec import TRAIN_ABLATION_EXCLUDE_FEATURES_5M

from .model_utils.artifact_ops import (
    build_model_id,
    feature_hash,
    git_sha,
    now_utc_str,
    save_model,
    write_json,
    write_model_files,
)
from .model_utils.data_ops import (
    load_dataset,
    load_label_config,
    prepare_training_table,
    resolve_dataset_path,
    resolve_split_config,
)
from .model_utils.metrics_ops import (
    build_edge_score_bucket_analysis,
    compute_worst_fold_mean_net_bps_all_tuned,
    evaluate_model_acceptance,
    resolve_acceptance_thresholds,
    train_oof_and_metrics,
)
from .model_utils.model_ops import (
    build_classifier_factory,
    build_model_factory,
    fit_model,
    get_default_classifier_params,
    get_default_lgbm_params,
    predict_model,
)
from .model_utils.shap_ops import build_oof_shap_artifacts
from .model_utils.split_ops import build_walk_forward_splits


class ModelTrainingRunner:
    EPS = 1e-9
    # 0 => early stopping is disabled in OOF fold training.
    RET_OOF_EARLY_STOPPING_ROUNDS = 0
    RET_FINAL_MIN_N_ESTIMATORS = 10

    def __init__(self):
        self.logger = get_logger(__name__)
        self.dataset_artifact_root = Path(DEFAULT_DATASET_ARTIFACT_ROOT).resolve()
        self.model_artifact_root = Path(DEFAULT_MODEL_ARTIFACT_ROOT).resolve()
        self.default_excluded_feature_columns = [str(c).strip() for c in TRAIN_ABLATION_EXCLUDE_FEATURES_5M if str(c).strip()]

    @staticmethod
    def _parse_date_ddmmyyyy(value: str, field_name: str) -> datetime:
        try:
            return datetime.strptime(str(value).strip(), "%d.%m.%Y").replace(tzinfo=timezone.utc)
        except Exception as exc:
            raise ValueError(f"{field_name} must be in DD.MM.YYYY format") from exc

    @staticmethod
    def _as_bool(raw: Any, default: bool) -> bool:
        if raw is None or raw == "":
            return bool(default)
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, (int, float)):
            return bool(raw)
        if isinstance(raw, str):
            lowered = raw.strip().lower()
            if lowered in {"1", "true", "t", "yes", "y", "on"}:
                return True
            if lowered in {"0", "false", "f", "no", "n", "off"}:
                return False
        return bool(default)

    @staticmethod
    def _as_optional_float(raw: Any) -> Optional[float]:
        if raw is None or raw == "":
            return None
        try:
            value = float(raw)
        except Exception:
            return None
        if not np.isfinite(value):
            return None
        return float(value)

    def _resolve_shap_enabled(self, setup_args: Dict[str, Any]) -> bool:
        optimizer_enabled = self._as_bool(setup_args.get("optimizer_enabled"), default=False)
        if optimizer_enabled:
            return False
        return self._as_bool(setup_args.get("shap_enabled"), default=True)

    def _resolve_date_filter_config(self, setup_args: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        start_raw = str(setup_args.get("start_date") or "").strip()
        end_raw = str(setup_args.get("end_date") or "").strip()
        if not start_raw and not end_raw:
            return None
        if bool(start_raw) != bool(end_raw):
            raise ValueError("start_date and end_date must be given together or both left empty")

        start_dt = self._parse_date_ddmmyyyy(start_raw, "start_date")
        end_dt = self._parse_date_ddmmyyyy(end_raw, "end_date")
        if start_dt > end_dt:
            raise ValueError("start_date must not be later than end_date")

        start_ts_ms = int(start_dt.timestamp() * 1000)
        end_ts_ms_inclusive = int(end_dt.timestamp() * 1000) + ((23 * 60 + 30) * 60 * 1000)
        return {
            "start_date": start_raw,
            "end_date": end_raw,
            "start_ts_ms": int(start_ts_ms),
            "end_ts_ms_inclusive": int(end_ts_ms_inclusive),
            "end_cutoff_hhmm": "23:30",
            "end_inclusive": True,
        }

    @staticmethod
    def _apply_date_filter(
        df_raw: pd.DataFrame,
        *,
        start_ts_ms: int,
        end_ts_ms_inclusive: int,
    ) -> pd.DataFrame:
        if "timestamp" not in df_raw.columns:
            raise ValueError("No timestamp column found in the dataset (required for the date filter)")

        ts_series = pd.to_numeric(df_raw["timestamp"], errors="coerce")
        mask = ts_series.notna() & (ts_series >= int(start_ts_ms)) & (ts_series <= int(end_ts_ms_inclusive))
        filtered = df_raw.loc[mask].copy()
        if not filtered.empty:
            filtered["timestamp"] = ts_series.loc[mask].astype(np.int64)
        return filtered

    def _resolve_feature_columns(self, setup_args: Dict[str, Any]) -> Dict[str, List[str]]:
        universe_raw = setup_args.get("feature_columns")
        if not isinstance(universe_raw, (list, tuple)):
            raise ValueError("feature_columns is required and must be a list/tuple")

        normalized: List[str] = []
        for item in universe_raw:
            name = str(item or "").strip()
            if name and name not in normalized:
                normalized.append(name)
        feature_universe = normalized
        if not feature_universe:
            raise ValueError("feature_columns must not be empty")

        dynamic_raw = setup_args.get("ablation_exclude_features")
        dynamic_list: List[str] = []
        if isinstance(dynamic_raw, (list, tuple, set)):
            dynamic_list = [str(x).strip() for x in dynamic_raw if str(x).strip()]
        elif isinstance(dynamic_raw, str):
            dynamic_list = [x.strip() for x in dynamic_raw.split(",") if x.strip()]

        feature_universe_set = set(feature_universe)
        default_excluded = [c for c in self.default_excluded_feature_columns if c in feature_universe_set]
        unknown_dynamic = sorted(set(dynamic_list) - feature_universe_set)
        if unknown_dynamic:
            self.logger.warning(
                "ModelTrainer dynamic ablation contains unknown columns, ignored - "
                f"unknown={unknown_dynamic}"
            )
        dynamic_excluded = [x for x in dynamic_list if x in feature_universe_set]

        excluded = set(default_excluded)
        excluded.update(dynamic_excluded)
        excluded_columns = [c for c in feature_universe if c in excluded]
        active_columns = [c for c in feature_universe if c not in excluded]
        if not active_columns:
            raise ValueError("Feature ablation left no active features")
        return {
            "active_columns": active_columns,
            "excluded_columns": excluded_columns,
            "default_excluded_columns": default_excluded,
            "dynamic_excluded_columns": [c for c in feature_universe if c in set(dynamic_excluded)],
            "unknown_dynamic_columns": unknown_dynamic,
            "feature_universe": list(feature_universe),
        }

    @classmethod
    def _resolve_decision_policy(cls, setup_args: Dict[str, Any]) -> Dict[str, float]:
        buffer_bps = cls._as_optional_float(setup_args.get("buffer_bps"))
        min_edge_score = cls._as_optional_float(setup_args.get("min_edge_score"))
        unc_floor_bps = cls._as_optional_float(setup_args.get("unc_floor_bps"))
        fee_bps = cls._as_optional_float(setup_args.get("fee_bps"))
        spread_bps = cls._as_optional_float(setup_args.get("spread_bps"))
        slippage_bps = cls._as_optional_float(setup_args.get("slippage_bps"))

        missing = []
        if buffer_bps is None:
            missing.append("buffer_bps")
        if min_edge_score is None:
            missing.append("min_edge_score")
        if unc_floor_bps is None:
            missing.append("unc_floor_bps")
        if fee_bps is None:
            missing.append("fee_bps")
        if spread_bps is None:
            missing.append("spread_bps")
        if slippage_bps is None:
            missing.append("slippage_bps")
        if missing:
            raise ValueError("Decision policy is missing required fields: " + ", ".join(missing))

        buffer = float(buffer_bps)
        score = float(min_edge_score)
        unc_floor = float(unc_floor_bps)
        fee = float(fee_bps)
        spread = float(spread_bps)
        slippage = float(slippage_bps)

        if buffer < 0.0:
            raise ValueError("buffer_bps must not be negative")
        if score < 0.0:
            raise ValueError("min_edge_score must not be negative")
        if unc_floor <= 0.0:
            raise ValueError("unc_floor_bps must be positive")
        if fee < 0.0:
            raise ValueError("fee_bps must not be negative")
        if spread < 0.0:
            raise ValueError("spread_bps must not be negative")
        if slippage < 0.0:
            raise ValueError("slippage_bps must not be negative")

        return {
            "buffer_bps": float(buffer),
            "min_edge_score": float(score),
            "unc_floor_bps": float(max(unc_floor, cls.EPS)),
            "fee_bps": float(fee),
            "spread_bps": float(spread),
            "slippage_bps": float(slippage),
            "est_cost_bps": float(fee + spread + slippage),
        }

    @classmethod
    def _compute_decision_metrics(
        cls,
        *,
        y_true: np.ndarray,
        pred_ret: np.ndarray,
        pred_unc: np.ndarray,
        est_cost: np.ndarray,
        buffer_bps: float,
        min_edge_score: float,
        unc_floor_bps: float,
    ) -> Dict[str, Any]:
        valid = np.isfinite(y_true) & np.isfinite(pred_ret) & np.isfinite(pred_unc) & np.isfinite(est_cost)
        edge_score_abs = np.full_like(pred_ret, np.nan, dtype=np.float64)
        expected_net = np.full_like(pred_ret, np.nan, dtype=np.float64)
        trade_mask = np.zeros(pred_ret.shape[0], dtype=bool)
        action = np.zeros(pred_ret.shape[0], dtype=np.float64)
        realized_net = np.full_like(pred_ret, np.nan, dtype=np.float64)

        if np.any(valid):
            unc_floor = max(float(unc_floor_bps), float(cls.EPS))
            edge_score_abs[valid] = np.abs(pred_ret[valid]) / np.maximum(np.maximum(pred_unc[valid], unc_floor), cls.EPS)
            expected_net[valid] = np.where(
                pred_ret[valid] >= 0.0,
                pred_ret[valid] - est_cost[valid],
                -pred_ret[valid] - est_cost[valid],
            )
            trade_mask[valid] = (expected_net[valid] > float(buffer_bps)) & (
                edge_score_abs[valid] >= float(min_edge_score)
            )
            action = np.where(trade_mask, np.sign(pred_ret), 0.0)
            realized_net[valid] = (action[valid] * y_true[valid]) - (np.abs(action[valid]) * est_cost[valid])

        total_rows = int(np.sum(valid))
        trade_count = int(np.sum(trade_mask))
        mean_net_all = float(np.mean(realized_net[valid])) if total_rows > 0 else 0.0
        mean_net_trade = float(np.mean(realized_net[trade_mask])) if trade_count > 0 else 0.0
        hit_rate = float(np.mean(realized_net[trade_mask] > 0.0)) if trade_count > 0 else 0.0
        bucket = build_edge_score_bucket_analysis(
            edge_score=edge_score_abs,
            trade_mask=trade_mask,
            realized_net_bps=realized_net,
            unc_floor_bps=max(float(unc_floor_bps), float(cls.EPS)),
        )
        top1 = float(bucket.get("cumulative", {}).get("top_1", {}).get("mean_net_bps_all", 0.0) or 0.0)
        p1_5 = float(bucket.get("bands", {}).get("p1_5", {}).get("mean_net_bps_all", 0.0) or 0.0)
        return {
            "edge_score_abs": edge_score_abs,
            "expected_net": expected_net,
            "trade_mask": trade_mask,
            "action": action,
            "realized_net": realized_net,
            "trade_count": int(trade_count),
            "trade_rate": float(trade_count / total_rows) if total_rows > 0 else 0.0,
            "mean_net_bps_all": mean_net_all,
            "mean_net_bps_trade": mean_net_trade,
            "hit_rate": hit_rate,
            "top1_mean_net_bps_all": top1,
            "p1_5_mean_net_bps_all": p1_5,
            "bucket_analysis": bucket,
        }

    def _run_classification_model(
        self,
        *,
        setup_args: Dict[str, Any],
        dataset_path: Path,
        model_artifact_root: Path,
        df_model: pd.DataFrame,
        feature_columns: List[str],
        target_column: str,
        primary_horizon_bars: int,
        label_config: Dict[str, Any],
        feature_cfg: Dict[str, Any],
        input_rows_total: int,
        rows_after_date_filter: int,
        date_filter_cfg: Optional[Dict[str, Any]],
        output_format: str,
    ) -> Dict[str, Any]:
        split_cfg = resolve_split_config(
            sample_count=len(df_model),
            setup_args=setup_args,
            default_purge=primary_horizon_bars,
            default_embargo=primary_horizon_bars,
        )
        folds = build_walk_forward_splits(sample_count=len(df_model), split_cfg=split_cfg)
        if not folds:
            raise ValueError("Could not build folds: the dataset size or split parameters are insufficient")

        x = df_model[feature_columns].to_numpy(dtype=np.float64, copy=False)
        y_raw = df_model[target_column].to_numpy(dtype=np.float64, copy=False)
        sample_weight = df_model["sample_weight"].to_numpy(dtype=np.float64, copy=False)
        class_values = sorted({int(v) for v in y_raw if np.isfinite(v)})
        if len(class_values) < 2:
            raise ValueError("The classification label must contain at least two classes")
        class_to_index = {value: idx for idx, value in enumerate(class_values)}
        index_to_class = {idx: value for value, idx in class_to_index.items()}
        y = np.asarray([class_to_index[int(v)] for v in y_raw], dtype=np.int64)
        class_count = int(len(class_values))

        lgbm_params = setup_args.get("lightgbm_params")
        if not isinstance(lgbm_params, dict):
            lgbm_params = {}
        cls_backend, cls_factory = build_classifier_factory(
            output_format=output_format,
            feature_names=feature_columns,
            params=lgbm_params,
            class_count=class_count,
        )
        default_params = get_default_classifier_params(output_format=output_format, class_count=class_count)
        default_params.update({str(k): v for k, v in lgbm_params.items() if v is not None})

        oof_proba = np.full((len(df_model), class_count), np.nan, dtype=np.float64)
        fold_id = np.full(len(df_model), -1, dtype=np.int64)
        fold_metrics: List[Dict[str, Any]] = []
        x_columns = list(feature_columns)
        for idx, (train_idx, val_idx) in enumerate(folds):
            train_classes = sorted(set(int(v) for v in y[train_idx]))
            if len(train_classes) < 2:
                fold_metrics.append({"fold": idx, "status": "skipped_single_class"})
                continue
            model = cls_factory()
            x_train = pd.DataFrame(x[train_idx], columns=x_columns, copy=False)
            x_val = pd.DataFrame(x[val_idx], columns=x_columns, copy=False)
            model.fit(x_train, y[train_idx], sample_weight=sample_weight[train_idx])
            probs = np.asarray(model.predict_proba(x_val), dtype=np.float64)
            model_classes = [int(v) for v in list(getattr(model, "classes_", []))]
            for col_idx, cls_idx in enumerate(model_classes):
                if 0 <= cls_idx < class_count:
                    oof_proba[val_idx, cls_idx] = probs[:, col_idx]
            pred_idx = np.nanargmax(oof_proba[val_idx], axis=1)
            accuracy = float(np.mean(pred_idx == y[val_idx])) if len(val_idx) else 0.0
            fold_id[val_idx] = idx
            fold_metrics.append(
                {
                    "fold": idx,
                    "status": "ok",
                    "train_rows": int(len(train_idx)),
                    "val_rows": int(len(val_idx)),
                    "accuracy": accuracy,
                }
            )

        valid_oof = np.isfinite(oof_proba).any(axis=1)
        if not np.any(valid_oof):
            raise ValueError("No classification OOF prediction coverage")
        pred_idx_all = np.full(len(df_model), -1, dtype=np.int64)
        pred_idx_all[valid_oof] = np.argmax(oof_proba[valid_oof], axis=1)
        oof_accuracy = float(np.mean(pred_idx_all[valid_oof] == y[valid_oof]))

        final_model = cls_factory()
        final_model.fit(pd.DataFrame(x, columns=x_columns, copy=False), y, sample_weight=sample_weight)

        model_id = build_model_id(model_name=setup_args.get("model_name"), dataset_path=dataset_path)
        artifact_dir = model_artifact_root / model_id
        artifact_dir.mkdir(parents=True, exist_ok=True)
        model_cls_file = save_model(
            artifact_dir=artifact_dir,
            model=final_model,
            name="model_cls",
            backend=cls_backend,
        )

        oof_payload: Dict[str, Any] = {
            "timestamp": df_model["timestamp"].to_numpy(copy=False),
            "symbol": df_model["symbol"].astype(str).to_numpy(copy=False),
            "y_true_class": [int(index_to_class[int(v)]) for v in y],
            "predicted_class": [
                int(index_to_class[int(v)]) if int(v) >= 0 else None
                for v in pred_idx_all
            ],
            "fold_id": fold_id,
        }
        for idx, original_class in index_to_class.items():
            oof_payload[f"prob_class_{original_class}"] = oof_proba[:, idx]
        oof_df = pd.DataFrame(oof_payload)
        if "source_price_t" in df_model.columns:
            oof_df["close"] = pd.to_numeric(df_model["source_price_t"], errors="coerce").to_numpy(copy=False)
        oof_path = artifact_dir / "oof_predictions.parquet"
        oof_df.to_parquet(oof_path, index=False)

        feature_manifest = {
            "feature_columns": feature_columns,
            "feature_hash_sha256": feature_hash(feature_columns),
            "target_column": target_column,
            "weight_column": "sample_weight",
            "required_columns": ["timestamp", "symbol"] + feature_columns,
            "canonical_plan_hash": str(setup_args.get("canonical_plan_hash") or ""),
            "config_hash": str(setup_args.get("config_hash") or ""),
            "schema_version": int(setup_args.get("schema_version") or 1),
            "op_catalog_version": int(setup_args.get("op_catalog_version") or 1),
            "primary_horizon_bars": int(primary_horizon_bars),
            "label_objective": str(label_config.get("objective") or setup_args.get("label_objective") or ""),
            "label_output_format": output_format,
            "label_spec_hash": str(label_config.get("label_spec_hash") or setup_args.get("label_spec_hash") or ""),
            "class_mapping": dict(label_config.get("class_mapping") or {}),
            "class_values": list(class_values),
            "class_to_index": {str(k): int(v) for k, v in class_to_index.items()},
            "model_task": "classification",
            "model_id": model_id,
            "created_utc": now_utc_str(),
        }
        write_json(artifact_dir / "feature_manifest.json", feature_manifest)

        dataset_report = {
            "source_path": str(dataset_path),
        }
        if date_filter_cfg is not None:
            dataset_report["date_filter"] = dict(date_filter_cfg)

        train_report = {
            "dataset": dataset_report,
            "feature_ablation": {
                "feature_universe": list(feature_cfg["feature_universe"]),
                "excluded_features": list(feature_cfg["excluded_columns"]),
                "active_feature_count": int(len(feature_columns)),
                "default_excluded_features": list(feature_cfg["default_excluded_columns"]),
                "dynamic_excluded_features": list(feature_cfg["dynamic_excluded_columns"]),
                "unknown_dynamic_features": list(feature_cfg["unknown_dynamic_columns"]),
            },
            "target_column": target_column,
            "primary_horizon_bars": int(primary_horizon_bars),
            "label_output_format": output_format,
            "class_values": list(class_values),
            "split_config": {
                "n_folds": split_cfg.n_folds,
                "min_train_bars": split_cfg.min_train_bars,
                "purge_bars": split_cfg.purge_bars,
                "embargo_bars": split_cfg.embargo_bars,
            },
            "model_backend": cls_backend,
            "model_params": dict(default_params),
            "fold_metrics": fold_metrics,
            "overall_metrics": {
                "accuracy": oof_accuracy,
                "valid_oof_rows": int(np.sum(valid_oof)),
            },
            "shap_artifacts": {"enabled": False, "ret_oof_file": None, "unc_oof_file": None, "report_file": None},
        }
        write_json(artifact_dir / "train_report.json", train_report)

        model_meta = {
            "model_id": model_id,
            "model_task": "classification",
            "created_utc": now_utc_str(),
            "git_sha": git_sha(),
            "dataset_source": str(dataset_path),
            "target_column": target_column,
            "primary_horizon_bars": int(primary_horizon_bars),
            "label_output_format": output_format,
            "class_values": list(class_values),
            "model_backend": cls_backend,
            "model_files": {"model_cls": model_cls_file},
            "feature_manifest_file": "feature_manifest.json",
            "train_report_file": "train_report.json",
            "oof_predictions_file": "oof_predictions.parquet",
        }
        write_json(artifact_dir / "model_meta.json", model_meta)

        return {
            "model_id": model_id,
            "model_task": "classification",
            "artifact_dir": str(artifact_dir),
            "rows_input": int(input_rows_total),
            "rows_after_date_filter": int(rows_after_date_filter),
            "rows_used": int(len(df_model)),
            "fold_count": int(len(folds)),
            "target_column": target_column,
            "primary_horizon_bars": int(primary_horizon_bars),
            "label_output_format": output_format,
            "class_values": list(class_values),
            "classifier_model_backend": cls_backend,
            "overall_metrics": train_report["overall_metrics"],
            "selection_status": "passed",
            "selection_passed": True,
            "selection_fail_reasons": [],
            "model_files": {"model_cls": model_cls_file},
            "shap_enabled": False,
            "shap_files": {"ret_oof": None, "unc_oof": None, "report": None},
            "feature_ablation": train_report["feature_ablation"],
            "decision_baseline": {
                "thresholds": {},
                "trade_count": 0,
                "trade_rate": 0.0,
                "mean_net_bps_all": 0.0,
                "mean_net_bps_trade": 0.0,
                "hit_rate": 0.0,
                "gate_passed": True,
                "gate_fail_reasons": [],
            },
        }

    async def run(self, setup_args: Dict[str, Any]) -> Dict[str, Any]:
        model_artifact_root_raw = str(setup_args.get("model_artifact_root") or "").strip()
        if model_artifact_root_raw:
            model_artifact_root = Path(model_artifact_root_raw).expanduser().resolve()
        else:
            model_artifact_root = self.model_artifact_root
        model_artifact_root.mkdir(parents=True, exist_ok=True)

        dataset_path = resolve_dataset_path(
            dataset_path_raw=setup_args.get("dataset_path"),
            dataset_artifact_root=self.dataset_artifact_root,
        )
        model_name = setup_args.get("model_name")
        feature_cfg = self._resolve_feature_columns(setup_args)
        feature_columns = feature_cfg["active_columns"]
        excluded_columns = feature_cfg["excluded_columns"]
        shap_enabled = self._resolve_shap_enabled(setup_args)

        df_raw = load_dataset(dataset_path)
        input_rows_total = int(len(df_raw))
        rows_after_date_filter = int(len(df_raw))
        date_filter_cfg = self._resolve_date_filter_config(setup_args)
        if date_filter_cfg is not None:
            df_raw = self._apply_date_filter(
                df_raw=df_raw,
                start_ts_ms=int(date_filter_cfg["start_ts_ms"]),
                end_ts_ms_inclusive=int(date_filter_cfg["end_ts_ms_inclusive"]),
            )
            rows_after_date_filter = int(len(df_raw))
            if rows_after_date_filter <= 0:
                raise ValueError("The dataset is empty after the date filter")

        label_config = load_label_config(dataset_path)
        prepared = prepare_training_table(
            df_raw=df_raw,
            primary_horizon_override=setup_args.get("primary_horizon_bars"),
            feature_columns=feature_columns,
            eps=self.EPS,
            label_config=label_config,
        )
        df_model = prepared["df"]
        target_column = prepared["target_column"]
        primary_horizon_bars = prepared["primary_horizon_bars"]
        label_output_format = str(
            label_config.get("output_format")
            or prepared.get("label_output_format")
            or setup_args.get("label_output_format")
            or "regression"
        ).strip().lower()

        if label_output_format != "regression":
            return self._run_classification_model(
                setup_args=setup_args,
                dataset_path=dataset_path,
                model_artifact_root=model_artifact_root,
                df_model=df_model,
                feature_columns=feature_columns,
                target_column=target_column,
                primary_horizon_bars=primary_horizon_bars,
                label_config=label_config,
                feature_cfg=feature_cfg,
                input_rows_total=input_rows_total,
                rows_after_date_filter=rows_after_date_filter,
                date_filter_cfg=date_filter_cfg,
                output_format=label_output_format,
            )

        split_cfg = resolve_split_config(
            sample_count=len(df_model),
            setup_args=setup_args,
            default_purge=primary_horizon_bars,
            default_embargo=primary_horizon_bars,
        )
        folds = build_walk_forward_splits(sample_count=len(df_model), split_cfg=split_cfg)
        if not folds:
            raise ValueError("Could not build folds: the dataset size or split parameters are insufficient")

        x = df_model[feature_columns].to_numpy(dtype=np.float64, copy=False)
        y = df_model[target_column].to_numpy(dtype=np.float64, copy=False)
        sample_weight = df_model["sample_weight"].to_numpy(dtype=np.float64, copy=False)
        est_cost_source = df_model["est_cost_bps"].to_numpy(dtype=np.float64, copy=False)
        decision_policy = self._resolve_decision_policy(setup_args)
        est_cost = np.full_like(est_cost_source, float(decision_policy["est_cost_bps"]), dtype=np.float64)

        lgbm_params = setup_args.get("lightgbm_params")
        if not isinstance(lgbm_params, dict):
            lgbm_params = {}

        ret_backend, ret_factory = build_model_factory(
            model_kind="ret",
            feature_names=feature_columns,
            params=lgbm_params,
        )
        unc_backend, unc_factory = build_model_factory(
            model_kind="unc",
            feature_names=feature_columns,
            params=lgbm_params,
        )
        ret_default_params = get_default_lgbm_params(model_kind="ret")
        unc_default_params = get_default_lgbm_params(model_kind="unc")
        ret_default_params.update({str(k): v for k, v in lgbm_params.items() if v is not None})
        unc_default_params.update({str(k): v for k, v in lgbm_params.items() if v is not None})
        ret_default_n_estimators = int(ret_default_params.get("n_estimators", 400))
        decision_buffer_bps = float(decision_policy["buffer_bps"])

        oof_pred_ret, fold_id, fold_metrics, overall_metrics, fold_artifacts = train_oof_and_metrics(
            x=x,
            y=y,
            sample_weight=sample_weight,
            est_cost=est_cost,
            folds=folds,
            model_factory=ret_factory,
            decision_buffer_bps=decision_buffer_bps,
            early_stopping_rounds=int(self.RET_OOF_EARLY_STOPPING_ROUNDS),
            logger=self.logger,
            return_fold_artifacts=bool(shap_enabled),
        )

        ret_fold_best_iterations = [
            int(payload["best_iteration"])
            for payload in fold_metrics
            if payload.get("best_iteration") is not None
        ]
        if ret_fold_best_iterations:
            ret_final_n_estimators = int(round(float(np.median(np.asarray(ret_fold_best_iterations, dtype=np.float64)))))
            ret_final_n_estimators = max(int(self.RET_FINAL_MIN_N_ESTIMATORS), int(ret_final_n_estimators))
        else:
            ret_final_n_estimators = int(ret_default_n_estimators)
        ret_model_full = ret_factory(n_estimators=int(ret_final_n_estimators))
        fit_model(ret_model_full, x, y, sample_weight)
        oof_valid = np.isfinite(oof_pred_ret)
        if int(np.sum(oof_valid)) < 1:
            raise ValueError("OOF prediction coverage is too low; the uncertainty model could not be trained")

        abs_error = np.full_like(oof_pred_ret, np.nan, dtype=np.float64)
        abs_error[oof_valid] = np.abs(y[oof_valid] - oof_pred_ret[oof_valid])
        unc_model_full = unc_factory()
        fit_model(unc_model_full, x[oof_valid], abs_error[oof_valid], sample_weight[oof_valid])
        pred_unc_full = np.clip(predict_model(unc_model_full, x), self.EPS, None)

        fixed_eval = self._compute_decision_metrics(
            y_true=y,
            pred_ret=oof_pred_ret,
            pred_unc=pred_unc_full,
            est_cost=est_cost,
            buffer_bps=decision_policy["buffer_bps"],
            min_edge_score=decision_policy["min_edge_score"],
            unc_floor_bps=decision_policy["unc_floor_bps"],
        )
        decision_params = {
            "buffer_bps": float(decision_policy["buffer_bps"]),
            "min_edge_score": float(decision_policy["min_edge_score"]),
            "unc_floor_bps": float(decision_policy["unc_floor_bps"]),
            "fee_bps": float(decision_policy["fee_bps"]),
            "spread_bps": float(decision_policy["spread_bps"]),
            "slippage_bps": float(decision_policy["slippage_bps"]),
            "est_cost_bps": float(decision_policy["est_cost_bps"]),
            "trade_count": int(fixed_eval["trade_count"]),
            "trade_rate": float(fixed_eval["trade_rate"]),
            "mean_net_bps_all": float(fixed_eval["mean_net_bps_all"]),
            "mean_net_bps_trade": float(fixed_eval["mean_net_bps_trade"]),
            "hit_rate": float(fixed_eval["hit_rate"]),
            "source": "run_config_decision_policy",
        }
        fixed_fold_eval = compute_worst_fold_mean_net_bps_all_tuned(
            y_true=y,
            pred_ret=oof_pred_ret,
            pred_unc=pred_unc_full,
            est_cost=est_cost,
            fold_id=fold_id,
            buffer_bps=decision_policy["buffer_bps"],
            min_edge_score=decision_policy["min_edge_score"],
            unc_floor_bps=decision_policy["unc_floor_bps"],
            eps=self.EPS,
        )
        selection_eval = evaluate_model_acceptance(
            overall_metrics=overall_metrics,
            fold_metrics=fold_metrics,
            decision_params=decision_params,
            sample_count=int(np.sum(np.isfinite(oof_pred_ret))),
            thresholds=resolve_acceptance_thresholds(setup_args=setup_args),
            worst_fold_mean_net_bps_all_override=fixed_fold_eval.get("worst_fold_mean_net_bps_all"),
        )

        model_id = build_model_id(model_name=model_name, dataset_path=dataset_path)
        artifact_dir = model_artifact_root / model_id
        artifact_dir.mkdir(parents=True, exist_ok=True)
        model_files = write_model_files(
            artifact_dir=artifact_dir,
            ret_model=ret_model_full,
            unc_model=unc_model_full,
            ret_backend=ret_backend,
            unc_backend=unc_backend,
        )

        shap_files = {"ret_oof": None, "unc_oof": None, "report": None}
        if shap_enabled:
            if not fold_artifacts:
                raise ValueError("fold_artifacts not found for SHAP")
            shap_payload = build_oof_shap_artifacts(
                x=x,
                y=y,
                sample_weight=sample_weight,
                timestamps=df_model["timestamp"].to_numpy(copy=False),
                symbols=df_model["symbol"].astype(str).to_numpy(copy=False),
                feature_columns=feature_columns,
                fold_artifacts=fold_artifacts,
                unc_model_factory=unc_factory,
                eps=self.EPS,
                logger=self.logger,
            )
            shap_ret_path = artifact_dir / "shap_ret_oof.parquet"
            shap_unc_path = artifact_dir / "shap_unc_oof.parquet"
            shap_report_path = artifact_dir / "shap_report.json"
            shap_payload["ret_df"].to_parquet(shap_ret_path, index=False)
            shap_payload["unc_df"].to_parquet(shap_unc_path, index=False)
            write_json(shap_report_path, shap_payload["report"])
            shap_files = {"ret_oof": str(shap_ret_path), "unc_oof": str(shap_unc_path), "report": str(shap_report_path)}

        oof_df = pd.DataFrame(
            {
                "timestamp": df_model["timestamp"].to_numpy(copy=False),
                "symbol": df_model["symbol"].astype(str).to_numpy(copy=False),
                "y_true_bps": y,
                "est_cost_bps": est_cost,
                "pred_ret_bps_oof": oof_pred_ret,
                "pred_unc_bps": pred_unc_full,
                "edge_score_oof": fixed_eval["edge_score_abs"],
                "expected_net_bps_oof": fixed_eval["expected_net"],
                "trade_flag_baseline_oof": fixed_eval["trade_mask"].astype(np.int8),
                "action_baseline_oof": fixed_eval["action"],
                "realized_net_bps_baseline_oof": fixed_eval["realized_net"],
                "abs_error_bps_oof": abs_error,
                "fold_id": fold_id,
            }
        )
        if "source_price_t" in df_model.columns:
            oof_df["close"] = pd.to_numeric(df_model["source_price_t"], errors="coerce").to_numpy(copy=False)
        oof_path = artifact_dir / "oof_predictions.parquet"
        oof_df.to_parquet(oof_path, index=False)

        feature_manifest = {
            "feature_columns": feature_columns,
            "feature_hash_sha256": feature_hash(feature_columns),
            "target_column": target_column,
            "weight_column": "sample_weight",
            "required_columns": ["timestamp", "symbol"] + feature_columns,
            "canonical_plan_hash": str(setup_args.get("canonical_plan_hash") or ""),
            "config_hash": str(setup_args.get("config_hash") or ""),
            "schema_version": int(setup_args.get("schema_version") or 1),
            "op_catalog_version": int(setup_args.get("op_catalog_version") or 1),
            "primary_horizon_bars": int(primary_horizon_bars),
            "label_objective": str(label_config.get("objective") or setup_args.get("label_objective") or ""),
            "label_output_format": "regression",
            "label_spec_hash": str(label_config.get("label_spec_hash") or setup_args.get("label_spec_hash") or ""),
            "class_mapping": dict(label_config.get("class_mapping") or {}),
            "model_task": "regression",
            "model_id": model_id,
            "created_utc": now_utc_str(),
        }
        write_json(artifact_dir / "feature_manifest.json", feature_manifest)

        dataset_report = {
            "source_path": str(dataset_path),
        }
        if date_filter_cfg is not None:
            dataset_report["date_filter"] = dict(date_filter_cfg)

        train_report = {
            "dataset": dataset_report,
            "feature_ablation": {
                "feature_universe": list(feature_cfg["feature_universe"]),
                "excluded_features": list(excluded_columns),
                "active_feature_count": int(len(feature_columns)),
                "default_excluded_features": list(feature_cfg["default_excluded_columns"]),
                "dynamic_excluded_features": list(feature_cfg["dynamic_excluded_columns"]),
                "unknown_dynamic_features": list(feature_cfg["unknown_dynamic_columns"]),
            },
            "target_column": target_column,
            "primary_horizon_bars": int(primary_horizon_bars),
            "split_config": {
                "n_folds": split_cfg.n_folds,
                "min_train_bars": split_cfg.min_train_bars,
                "purge_bars": split_cfg.purge_bars,
                "embargo_bars": split_cfg.embargo_bars,
            },
            "model_backends": {"ret": ret_backend, "unc": unc_backend},
            "model_params": {
                "ret_default": dict(ret_default_params),
                "unc_default": dict(unc_default_params),
                "ret_oof_early_stopping_rounds": int(self.RET_OOF_EARLY_STOPPING_ROUNDS),
                "ret_fold_best_iterations": list(ret_fold_best_iterations),
                "ret_final_params": {
                    **dict(ret_default_params),
                    "n_estimators": int(ret_final_n_estimators),
                },
            },
            "fold_metrics": fold_metrics,
            "overall_metrics": overall_metrics,
            "bucket_analysis": {
                    "edge_score_oof": fixed_eval["bucket_analysis"],
            },
            "shap_artifacts": {
                "enabled": bool(shap_enabled),
                "ret_oof_file": "shap_ret_oof.parquet" if shap_enabled else None,
                "unc_oof_file": "shap_unc_oof.parquet" if shap_enabled else None,
                "report_file": "shap_report.json" if shap_enabled else None,
            },
        }
        write_json(artifact_dir / "train_report.json", train_report)

        model_meta = {
            "model_id": model_id,
            "model_task": "regression",
            "created_utc": now_utc_str(),
            "git_sha": git_sha(),
            "dataset_source": str(dataset_path),
            "target_column": target_column,
            "primary_horizon_bars": int(primary_horizon_bars),
            "label_output_format": "regression",
            "ret_oof_early_stopping_rounds": int(self.RET_OOF_EARLY_STOPPING_ROUNDS),
            "ret_fold_best_iterations": list(ret_fold_best_iterations),
            "ret_final_n_estimators": int(ret_final_n_estimators),
            "model_backends": {"ret": ret_backend, "unc": unc_backend},
            "model_files": model_files,
            "feature_manifest_file": "feature_manifest.json",
            "train_report_file": "train_report.json",
            "oof_predictions_file": "oof_predictions.parquet",
            "shap_files": {
                "ret_oof": "shap_ret_oof.parquet" if shap_enabled else None,
                "unc_oof": "shap_unc_oof.parquet" if shap_enabled else None,
                "report": "shap_report.json" if shap_enabled else None,
            },
        }
        write_json(artifact_dir / "model_meta.json", model_meta)

        return {
            "model_id": model_id,
            "model_task": "regression",
            "artifact_dir": str(artifact_dir),
            "rows_input": int(input_rows_total),
            "rows_after_date_filter": int(rows_after_date_filter),
            "rows_used": int(len(df_model)),
            "fold_count": int(len(folds)),
            "target_column": target_column,
            "primary_horizon_bars": int(primary_horizon_bars),
            "label_output_format": "regression",
            "ret_model_backend": ret_backend,
            "unc_model_backend": unc_backend,
            "overall_metrics": overall_metrics,
            "selection_status": selection_eval.get("status"),
            "selection_passed": bool(selection_eval.get("passed", False)),
            "selection_fail_reasons": list(selection_eval.get("fail_reasons", [])),
            "model_files": model_files,
            "shap_enabled": bool(shap_enabled),
            "shap_files": dict(shap_files),
            "feature_ablation": train_report["feature_ablation"],
            "ret_oof_early_stopping_rounds": int(self.RET_OOF_EARLY_STOPPING_ROUNDS),
            "ret_fold_best_iterations": list(ret_fold_best_iterations),
            "ret_final_n_estimators": int(ret_final_n_estimators),
            "decision_baseline": {
                "thresholds": {
                    "buffer_bps": float(decision_policy["buffer_bps"]),
                    "min_edge_score": float(decision_policy["min_edge_score"]),
                    "unc_floor_bps": float(decision_policy["unc_floor_bps"]),
                },
                "trade_count": int(decision_params.get("trade_count", 0) or 0),
                "trade_rate": float(decision_params.get("trade_rate", 0.0) or 0.0),
                "mean_net_bps_all": float(decision_params.get("mean_net_bps_all", 0.0) or 0.0),
                "mean_net_bps_trade": float(decision_params.get("mean_net_bps_trade", 0.0) or 0.0),
                "hit_rate": float(decision_params.get("hit_rate", 0.0) or 0.0),
                "top1_mean_net_bps_all": float(fixed_eval["top1_mean_net_bps_all"]),
                "p1_5_mean_net_bps_all": float(fixed_eval["p1_5_mean_net_bps_all"]),
                "worst_fold_mean_net_bps_all": float(
                    fixed_fold_eval.get("worst_fold_mean_net_bps_all", float("-inf"))
                ),
                "gate_passed": bool(selection_eval.get("passed", False)),
                "gate_fail_reasons": list(selection_eval.get("fail_reasons", [])),
            },
        }
