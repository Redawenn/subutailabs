from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

try:
    import lightgbm as lgb
except Exception as exc:
    raise ImportError(
        "lightgbm is a required dependency. Please make sure lightgbm is installed in the environment."
    ) from exc


def build_model_factory(
    model_kind: str,
    feature_names: Optional[List[str]] = None,
    params: Optional[Dict[str, Any]] = None,
) -> Tuple[str, Callable[..., Any]]:
    if str(model_kind) not in {"ret", "unc"}:
        raise ValueError(f"Invalid model_kind: {model_kind}")

    base_params = get_default_lgbm_params(model_kind=model_kind)
    if isinstance(params, dict):
        for key, value in params.items():
            if value is not None:
                base_params[str(key)] = value

    def _factory(**overrides):
        merged = dict(base_params)
        if isinstance(overrides, dict):
            for key, value in overrides.items():
                if value is not None:
                    merged[str(key)] = value
        model = lgb.LGBMRegressor(**merged)
        if feature_names:
            # Keep the canonical column names in the model record.
            model._subutai_feature_names = tuple(str(col) for col in feature_names)
        return model

    return "lightgbm", _factory


def build_classifier_factory(
    *,
    output_format: str,
    feature_names: Optional[List[str]] = None,
    params: Optional[Dict[str, Any]] = None,
    class_count: int = 2,
) -> Tuple[str, Callable[..., Any]]:
    normalized_output = str(output_format or "").strip().lower()
    if normalized_output not in {"binary_classification", "three_class_classification", "multi_class_classification"}:
        raise ValueError(f"Invalid classifier output_format: {output_format}")

    base_params = get_default_classifier_params(
        output_format=normalized_output,
        class_count=class_count,
    )
    if isinstance(params, dict):
        for key, value in params.items():
            if value is not None:
                base_params[str(key)] = value

    def _factory(**overrides):
        merged = dict(base_params)
        if isinstance(overrides, dict):
            for key, value in overrides.items():
                if value is not None:
                    merged[str(key)] = value
        model = lgb.LGBMClassifier(**merged)
        if feature_names:
            model._subutai_feature_names = tuple(str(col) for col in feature_names)
        return model

    return "lightgbm", _factory


def get_default_lgbm_params(model_kind: str) -> Dict[str, Any]:
    if str(model_kind) not in {"ret", "unc"}:
        raise ValueError(f"Invalid model_kind: {model_kind}")
    return {
        "objective": "regression",
        "n_estimators": 400 if model_kind == "ret" else 300,
        "learning_rate": 0.05,
        "num_leaves": 31,
        "subsample": 0.8,
        "colsample_bytree": 0.8,
        "reg_alpha": 0.5,
        "reg_lambda": 5.0,
        "min_child_samples": 50,
        "random_state": 42,
        "n_jobs": -1,
        # Removes LightGBM's auto thread-layout test overhead message.
        "force_col_wise": True,
        # Silences LightGBM warning/info lines (e.g. best gain: -inf spam).
        "verbosity": -1,
    }


def get_default_classifier_params(*, output_format: str, class_count: int = 2) -> Dict[str, Any]:
    normalized_output = str(output_format or "").strip().lower()
    params: Dict[str, Any] = {
        "n_estimators": 300,
        "learning_rate": 0.05,
        "num_leaves": 31,
        "subsample": 0.8,
        "colsample_bytree": 0.8,
        "reg_alpha": 0.5,
        "reg_lambda": 5.0,
        "min_child_samples": 50,
        "random_state": 42,
        "n_jobs": -1,
        "force_col_wise": True,
        "verbosity": -1,
    }
    if normalized_output == "binary_classification":
        params["objective"] = "binary"
    else:
        params["objective"] = "multiclass"
        params["num_class"] = max(2, int(class_count))
    return params


def _to_2d_float64(x: Any) -> np.ndarray:
    arr = np.asarray(x, dtype=np.float64)
    if arr.ndim != 2:
        raise ValueError(f"Expected a 2D feature matrix, got ndim: {arr.ndim}")
    return arr


def _to_1d_float64(x: Any, name: str) -> np.ndarray:
    arr = np.asarray(x, dtype=np.float64).reshape(-1)
    if arr.ndim != 1:
        raise ValueError(f"Expected a 1D vector ({name})")
    return arr


def _resolve_feature_names(model: Any, n_features: int) -> Tuple[str, ...]:
    existing = getattr(model, "_subutai_feature_names", None)
    if isinstance(existing, (list, tuple)) and len(existing) == n_features:
        return tuple(str(col) for col in existing)

    names = tuple(f"f_{idx}" for idx in range(n_features))
    setattr(model, "_subutai_feature_names", names)
    return names


def fit_model(
    model: Any,
    x: np.ndarray,
    y: np.ndarray,
    sample_weight: np.ndarray,
    *,
    x_val: Optional[np.ndarray] = None,
    y_val: Optional[np.ndarray] = None,
    early_stopping_rounds: Optional[int] = None,
):
    x_arr = _to_2d_float64(x)
    y_arr = _to_1d_float64(y, "y")
    w_arr = _to_1d_float64(sample_weight, "sample_weight")
    if x_arr.shape[0] != y_arr.shape[0]:
        raise ValueError(
            f"Row count mismatch: x={x_arr.shape[0]}, y={y_arr.shape[0]}"
        )
    if x_arr.shape[0] != w_arr.shape[0]:
        raise ValueError(
            f"Row count mismatch: x={x_arr.shape[0]}, sample_weight={w_arr.shape[0]}"
        )

    feature_names = _resolve_feature_names(model=model, n_features=x_arr.shape[1])
    x_df = pd.DataFrame(x_arr, columns=feature_names, copy=False)

    fit_kwargs: Dict[str, Any] = {"sample_weight": w_arr}

    has_val = (x_val is not None) or (y_val is not None)
    if has_val:
        if x_val is None or y_val is None:
            raise ValueError("x_val and y_val must be given together for early stopping")
        x_val_arr = _to_2d_float64(x_val)
        y_val_arr = _to_1d_float64(y_val, "y_val")
        if x_val_arr.shape[0] != y_val_arr.shape[0]:
            raise ValueError(
                f"Validation row count mismatch: x_val={x_val_arr.shape[0]}, y_val={y_val_arr.shape[0]}"
            )
        if x_val_arr.shape[1] != x_arr.shape[1]:
            raise ValueError(
                f"Feature count mismatch: train={x_arr.shape[1]}, val={x_val_arr.shape[1]}"
            )
        x_val_df = pd.DataFrame(x_val_arr, columns=feature_names, copy=False)
        fit_kwargs["eval_set"] = [(x_val_df, y_val_arr)]
        fit_kwargs["eval_metric"] = "l2"

        rounds = int(early_stopping_rounds or 0)
        if rounds > 0:
            fit_kwargs["callbacks"] = [
                lgb.early_stopping(stopping_rounds=rounds, verbose=False)
            ]

    model.fit(x_df, y_arr, **fit_kwargs)


def predict_model(model: Any, x: np.ndarray) -> np.ndarray:
    x_arr = _to_2d_float64(x)
    feature_names = _resolve_feature_names(model=model, n_features=x_arr.shape[1])
    x_df = pd.DataFrame(x_arr, columns=feature_names, copy=False)
    pred = model.predict(x_df)
    return _to_1d_float64(pred, "prediction")


def get_best_iteration(model: Any) -> Optional[int]:
    value = getattr(model, "best_iteration_", None)
    if value is None:
        return None
    try:
        best = int(value)
    except Exception:
        return None
    if best <= 0:
        return None
    return best


def predict_contrib_model(model: Any, x: np.ndarray) -> np.ndarray:
    x_arr = _to_2d_float64(x)
    feature_names = _resolve_feature_names(model=model, n_features=x_arr.shape[1])
    x_df = pd.DataFrame(x_arr, columns=feature_names, copy=False)
    booster = getattr(model, "booster_", None)
    if booster is None:
        raise ValueError("Model booster_ object not found (needed for pred_contrib)")
    contrib = booster.predict(x_df, pred_contrib=True)
    contrib_arr = np.asarray(contrib, dtype=np.float64)
    if contrib_arr.ndim != 2:
        raise ValueError(f"pred_contrib must return a 2D matrix, got ndim: {contrib_arr.ndim}")
    expected_cols = x_arr.shape[1] + 1
    if contrib_arr.shape[0] != x_arr.shape[0] or contrib_arr.shape[1] != expected_cols:
        raise ValueError(
            "pred_contrib does not have the expected shape: "
            f"shape={contrib_arr.shape}, expected=({x_arr.shape[0]}, {expected_cols})"
        )
    return contrib_arr
