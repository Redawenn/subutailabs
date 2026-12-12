import time
from typing import Any, Callable, Dict, List, Optional

import numpy as np
import pandas as pd

from .model_ops import fit_model, predict_contrib_model, predict_model


def _to_feature_shap_columns(prefix: str, feature_columns: List[str]) -> List[str]:
    return [f"{prefix}{name}" for name in feature_columns]


def _reconstruction_stats(errors: np.ndarray) -> Dict[str, Any]:
    finite = errors[np.isfinite(errors)]
    if finite.size < 1:
        return {
            "rows": 0,
            "mae": None,
            "p95_abs": None,
            "max_abs": None,
        }
    abs_err = np.abs(finite)
    return {
        "rows": int(finite.size),
        "mae": float(np.mean(abs_err)),
        "p95_abs": float(np.percentile(abs_err, 95)),
        "max_abs": float(np.max(abs_err)),
    }


def _feature_direction_corr(feature_values: np.ndarray, shap_values: np.ndarray) -> Optional[float]:
    """Pearson correlation between the feature value and the SHAP value.

    Gives the sign direction: positive => the prediction rises as the feature rises (pushes up),
    negative => pushes down. Constant array / insufficient data => None."""
    mask = np.isfinite(feature_values) & np.isfinite(shap_values)
    if int(np.sum(mask)) < 3:
        return None
    fv = feature_values[mask]
    sv = shap_values[mask]
    if float(np.std(fv)) <= 0.0 or float(np.std(sv)) <= 0.0:
        return None
    try:
        corr = float(np.corrcoef(fv, sv)[0, 1])
    except Exception:
        return None
    return corr if np.isfinite(corr) else None


def _top_mean_abs_features(
    *,
    shap_values: np.ndarray,
    feature_columns: List[str],
    top_k: int = 15,
    feature_matrix: Optional[np.ndarray] = None,
) -> List[Dict[str, Any]]:
    if shap_values.ndim != 2 or shap_values.shape[1] != len(feature_columns):
        return []
    valid_rows = np.any(np.isfinite(shap_values), axis=1)
    if int(np.sum(valid_rows)) < 1:
        return []
    abs_values = np.abs(shap_values[valid_rows])
    mean_abs = np.nanmean(abs_values, axis=0)
    max_abs = np.nanmax(abs_values, axis=0)
    signed_mean = np.nanmean(shap_values[valid_rows], axis=0)
    if mean_abs.size < 1:
        return []
    order = np.argsort(np.nan_to_num(mean_abs, nan=-np.inf))[::-1]
    payload: List[Dict[str, Any]] = []
    for idx in order[: max(1, int(top_k))]:
        if not np.isfinite(mean_abs[idx]):
            continue
        direction_corr: Optional[float] = None
        if feature_matrix is not None and feature_matrix.shape[1] == len(feature_columns):
            direction_corr = _feature_direction_corr(
                feature_matrix[:, int(idx)].astype(np.float64, copy=False),
                shap_values[:, int(idx)].astype(np.float64, copy=False),
            )
        payload.append(
            {
                "feature": str(feature_columns[int(idx)]),
                "mean_abs_shap": float(mean_abs[idx]),
                "max_abs_shap": float(max_abs[idx]) if np.isfinite(max_abs[idx]) else None,
                "signed_mean_shap": float(signed_mean[int(idx)]) if np.isfinite(signed_mean[int(idx)]) else None,
                "direction_corr": direction_corr,
            }
        )
    return payload


def build_oof_shap_artifacts(
    *,
    x: np.ndarray,
    y: np.ndarray,
    sample_weight: np.ndarray,
    timestamps: np.ndarray,
    symbols: np.ndarray,
    feature_columns: List[str],
    fold_artifacts: Optional[List[Dict[str, Any]]],
    unc_model_factory: Callable[[], Any],
    eps: float,
    logger: Optional[Any] = None,
) -> Dict[str, Any]:
    if not fold_artifacts:
        raise ValueError("fold_artifacts not found for SHAP")

    n_rows, n_features = x.shape
    if n_features != len(feature_columns):
        raise ValueError("The x feature dimension does not match the feature_columns length")

    fold_id = np.full(n_rows, -1, dtype=np.int64)

    ret_pred_oof = np.full(n_rows, np.nan, dtype=np.float64)
    ret_base = np.full(n_rows, np.nan, dtype=np.float64)
    ret_shap = np.full((n_rows, n_features), np.nan, dtype=np.float64)

    unc_pred_oof = np.full(n_rows, np.nan, dtype=np.float64)
    unc_target_abs_error = np.full(n_rows, np.nan, dtype=np.float64)
    unc_base = np.full(n_rows, np.nan, dtype=np.float64)
    unc_shap = np.full((n_rows, n_features), np.nan, dtype=np.float64)

    fold_total = int(len(fold_artifacts))
    for fold_ord, artifact in enumerate(fold_artifacts, start=1):
        fold_started = time.perf_counter()
        current_fold = int(artifact.get("fold", -1))
        train_idx = np.asarray(artifact["train_idx"], dtype=np.int64)
        val_idx = np.asarray(artifact["val_idx"], dtype=np.int64)
        ret_model = artifact["model"]
        if logger is not None:
            logger.info(
                "SHAP fold starting - "
                f"fold={current_fold} ({fold_ord}/{fold_total}), "
                f"train_size={int(train_idx.size)}, val_size={int(val_idx.size)}"
            )

        if val_idx.size < 1:
            if logger is not None:
                logger.warning(
                    f"SHAP fold skipped (empty validation set) - fold={current_fold} ({fold_ord}/{fold_total})"
                )
            continue

        pred_val = np.asarray(artifact.get("pred_val"), dtype=np.float64).reshape(-1)
        if pred_val.shape[0] != val_idx.shape[0]:
            pred_val = predict_model(ret_model, x[val_idx])

        ret_contrib = predict_contrib_model(ret_model, x[val_idx])
        ret_fold_shap = ret_contrib[:, :n_features]
        ret_fold_base = ret_contrib[:, n_features]

        fold_id[val_idx] = current_fold
        ret_pred_oof[val_idx] = pred_val
        ret_base[val_idx] = ret_fold_base
        ret_shap[val_idx, :] = ret_fold_shap

        if train_idx.size < 2:
            if logger is not None:
                logger.warning(
                    f"UNC SHAP fold skipped: fold={current_fold}, train_size={int(train_idx.size)}"
                )
            continue

        pred_train_ret = predict_model(ret_model, x[train_idx])
        unc_train_target = np.abs(y[train_idx] - pred_train_ret)
        unc_model = unc_model_factory()
        fit_model(unc_model, x[train_idx], unc_train_target, sample_weight[train_idx])

        unc_pred_val = np.maximum(predict_model(unc_model, x[val_idx]), float(eps))
        unc_contrib = predict_contrib_model(unc_model, x[val_idx])
        unc_fold_shap = unc_contrib[:, :n_features]
        unc_fold_base = unc_contrib[:, n_features]
        unc_val_target = np.abs(y[val_idx] - pred_val)

        unc_pred_oof[val_idx] = unc_pred_val
        unc_target_abs_error[val_idx] = unc_val_target
        unc_base[val_idx] = unc_fold_base
        unc_shap[val_idx, :] = unc_fold_shap
        if logger is not None:
            logger.info(
                "SHAP fold completed - "
                f"fold={current_fold} ({fold_ord}/{fold_total}), "
                f"sec={time.perf_counter() - fold_started:.3f}"
            )

    ret_shap_sum = ret_base + np.nansum(ret_shap, axis=1)
    ret_recon_error = ret_shap_sum - ret_pred_oof

    unc_shap_sum = unc_base + np.nansum(unc_shap, axis=1)
    unc_recon_error = unc_shap_sum - unc_pred_oof

    ret_cols = _to_feature_shap_columns("shap_ret__", feature_columns)
    unc_cols = _to_feature_shap_columns("shap_unc__", feature_columns)

    ret_df = pd.DataFrame(
        {
            "timestamp": timestamps.astype(np.int64, copy=False),
            "symbol": pd.Series(symbols, copy=False).astype(str),
            "fold_id": fold_id.astype(np.int64, copy=False),
            "y_true_bps": y.astype(np.float64, copy=False),
            "pred_ret_bps_oof": ret_pred_oof,
            "abs_error_ret_bps_oof": np.abs(y - ret_pred_oof),
            "shap_base_value_ret": ret_base,
            "shap_sum_ret": ret_shap_sum,
            "shap_reconstruction_error_ret": ret_recon_error,
        }
    )
    ret_df[ret_cols] = pd.DataFrame(ret_shap, columns=ret_cols)

    unc_df = pd.DataFrame(
        {
            "timestamp": timestamps.astype(np.int64, copy=False),
            "symbol": pd.Series(symbols, copy=False).astype(str),
            "fold_id": fold_id.astype(np.int64, copy=False),
            "target_abs_error_bps": unc_target_abs_error,
            "pred_unc_bps_oof": unc_pred_oof,
            "shap_base_value_unc": unc_base,
            "shap_sum_unc": unc_shap_sum,
            "shap_reconstruction_error_unc": unc_recon_error,
        }
    )
    unc_df[unc_cols] = pd.DataFrame(unc_shap, columns=unc_cols)

    report = {
        "method": {
            "ret": "OOF fold model pred_contrib",
            "unc": (
                "OOF fold UNC model pred_contrib (trained on the fold-train ret in-sample residual, reported on fold-val)"
            ),
        },
        "rows": {
            "total_rows": int(n_rows),
            "ret_oof_rows": int(np.sum(np.isfinite(ret_pred_oof))),
            "unc_oof_rows": int(np.sum(np.isfinite(unc_pred_oof))),
        },
        "reconstruction": {
            "ret": _reconstruction_stats(ret_recon_error),
            "unc": _reconstruction_stats(unc_recon_error),
        },
        "global_importance": {
            "ret_top_mean_abs": _top_mean_abs_features(
                shap_values=ret_shap, feature_columns=feature_columns, feature_matrix=x
            ),
            "unc_top_mean_abs": _top_mean_abs_features(
                shap_values=unc_shap, feature_columns=feature_columns, feature_matrix=x
            ),
        },
    }

    return {
        "ret_df": ret_df,
        "unc_df": unc_df,
        "report": report,
    }
