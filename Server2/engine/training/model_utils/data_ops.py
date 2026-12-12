import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from .types import SplitConfig


def resolve_dataset_path(dataset_path_raw: Any, dataset_artifact_root: Path) -> Path:
    raw = str(dataset_path_raw or "").strip()
    if not raw:
        return _auto_resolve_dataset_path(dataset_artifact_root)

    input_path = Path(raw)
    candidates: List[Path] = []

    if input_path.is_absolute():
        candidates.append(input_path)
    else:
        candidates.append((Path.cwd() / input_path).resolve())
        candidates.append((dataset_artifact_root / input_path).resolve())

    expanded: List[Path] = []
    for candidate in candidates:
        expanded.append(candidate)
        # The dataset folder contains a single labeled_{timeframe}.parquet; search with a glob
        # to find it independently of the timeframe.
        if candidate.is_dir() or candidate.suffix.lower() != ".parquet":
            expanded.extend(sorted(candidate.glob("labeled_*.parquet")))

    seen = set()
    for candidate in expanded:
        key = str(candidate.resolve()) if candidate.exists() else str(candidate)
        if key in seen:
            continue
        seen.add(key)
        if candidate.exists() and candidate.is_file():
            return candidate.resolve()

    raise ValueError(f"Dataset not found: {raw}")


def _auto_resolve_dataset_path(dataset_artifact_root: Path) -> Path:
    root = Path(dataset_artifact_root).resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"Dataset root not found: {root}")

    candidates: List[Path] = []

    for direct in sorted(root.glob("labeled_*.parquet")):
        if direct.is_file():
            candidates.append(direct.resolve())

    for path in root.rglob("labeled_*.parquet"):
        if path.is_file():
            candidates.append(path.resolve())

    if not candidates:
        raise ValueError(
            f"Automatic dataset selection failed: no labeled_*.parquet found under {root}"
        )

    unique = sorted(set(candidates), key=lambda p: str(p))
    unique.sort(key=lambda p: (p.stat().st_mtime, str(p)), reverse=True)
    return unique[0]


def load_dataset(dataset_path: Path) -> pd.DataFrame:
    df = pd.read_parquet(dataset_path)
    if df is None or df.empty:
        raise ValueError(f"Dataset is empty: {dataset_path}")
    return df


def load_label_config(dataset_path: Path) -> Dict[str, Any]:
    cfg_path = dataset_path.parent / "label_config.json"
    if not cfg_path.exists():
        return {}
    try:
        return json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def prepare_training_table(
    df_raw: pd.DataFrame,
    primary_horizon_override: Optional[int],
    feature_columns: List[str],
    eps: float,
    label_config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    label_cfg = label_config if isinstance(label_config, dict) else {}
    output_format = str(label_cfg.get("output_format") or "").strip().lower()
    configured_target = str(label_cfg.get("target_column") or "").strip()
    if not output_format:
        raise ValueError("label_config.output_format is required in clean migration mode")
    if not configured_target:
        raise ValueError("label_config.target_column is required in clean migration mode")

    required_base = ["timestamp", "symbol"]
    missing_base = [col for col in required_base if col not in df_raw.columns]
    if missing_base:
        raise ValueError(f"Dataset is missing required columns: {missing_base}")

    missing_features = [col for col in feature_columns if col not in df_raw.columns]
    if missing_features:
        raise ValueError(f"Missing feature columns: {missing_features}")

    primary_horizon = resolve_primary_horizon(
        df_raw=df_raw,
        override=primary_horizon_override,
        label_config=label_cfg,
    )
    target_column = resolve_target_column(
        df_raw=df_raw,
        primary_horizon=primary_horizon,
        configured_target=configured_target,
    )

    columns = [
        "timestamp",
        "symbol",
        target_column,
    ] + feature_columns
    for optional in ["sample_weight", "est_cost_bps", "valid"]:
        if optional in df_raw.columns:
            columns.append(optional)
    columns = list(dict.fromkeys(columns))
    df = df_raw.loc[:, columns].copy()

    df["timestamp"] = pd.to_numeric(df["timestamp"], errors="coerce")
    df[target_column] = pd.to_numeric(df[target_column], errors="coerce")
    if "sample_weight" not in df.columns:
        df["sample_weight"] = 1.0
    if "est_cost_bps" not in df.columns:
        df["est_cost_bps"] = 0.0
    df["sample_weight"] = pd.to_numeric(df["sample_weight"], errors="coerce")
    df["est_cost_bps"] = pd.to_numeric(df["est_cost_bps"], errors="coerce")
    if "valid" in df.columns:
        df = df[df["valid"].astype(bool)].copy()

    for col in feature_columns:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df.replace([np.inf, -np.inf], np.nan, inplace=True)
    df[feature_columns] = df[feature_columns].fillna(0.0)
    df["sample_weight"] = df["sample_weight"].fillna(1.0).clip(lower=eps)
    df["est_cost_bps"] = df["est_cost_bps"].fillna(0.0)

    df = df.dropna(subset=["timestamp", target_column]).copy()
    if df.empty:
        raise ValueError("No valid rows remained for modeling")

    df["timestamp"] = df["timestamp"].astype(np.int64)
    df["symbol"] = df["symbol"].astype(str)
    df.sort_values(["timestamp", "symbol"], inplace=True)
    df = df.reset_index(drop=True)

    resolved_output = output_format
    if not resolved_output and "label_output_format" in df_raw.columns:
        values = df_raw["label_output_format"].dropna()
        if not values.empty:
            resolved_output = str(values.iloc[0]).strip().lower()

    return {
        "df": df,
        "target_column": target_column,
        "primary_horizon_bars": primary_horizon,
        "label_output_format": resolved_output,
    }


def resolve_primary_horizon(
    df_raw: pd.DataFrame,
    override: Optional[int],
    label_config: Optional[Dict[str, Any]] = None,
) -> int:
    if override is not None:
        try:
            value = int(override)
        except Exception:
            value = 0
        if value > 0:
            return value

    label_cfg = label_config if isinstance(label_config, dict) else {}
    try:
        label_horizon = int(label_cfg.get("horizon_bars") or 0)
    except Exception:
        label_horizon = 0
    if label_horizon > 0:
        return label_horizon

    if override in {2, 3}:
        return int(override)

    if "primary_horizon_bars" in df_raw.columns:
        values = pd.to_numeric(df_raw["primary_horizon_bars"], errors="coerce").dropna()
        if not values.empty:
            val = int(round(float(values.iloc[0])))
            if val in {2, 3}:
                return val
    return 3


def resolve_target_column(df_raw: pd.DataFrame, primary_horizon: int, configured_target: str = "") -> str:
    if configured_target and configured_target in df_raw.columns:
        return configured_target
    raise ValueError("Target column not found")


def resolve_split_config(
    sample_count: int,
    setup_args: Dict[str, Any],
    default_purge: int,
    default_embargo: int,
) -> SplitConfig:
    n_folds = int(setup_args.get("n_folds") or 5)
    n_folds = max(2, n_folds)

    auto_min_train = max(50, int(sample_count * 0.40))
    min_train_bars = int(setup_args.get("min_train_bars") or auto_min_train)
    min_train_bars = max(10, min_train_bars)
    min_train_bars = min(min_train_bars, max(10, sample_count - 2))

    purge_bars = int(setup_args.get("purge_bars") or max(1, int(default_purge)))
    embargo_bars = int(setup_args.get("embargo_bars") or max(0, int(default_embargo)))

    return SplitConfig(
        n_folds=n_folds,
        min_train_bars=min_train_bars,
        purge_bars=max(1, purge_bars),
        embargo_bars=max(0, embargo_bars),
    )
