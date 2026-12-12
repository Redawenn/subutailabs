import hashlib
import json
import math
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np


def write_model_files(
    artifact_dir: Path,
    ret_model: Any,
    unc_model: Any,
    ret_backend: str,
    unc_backend: str,
) -> Dict[str, str]:
    ret_file = save_model(artifact_dir=artifact_dir, model=ret_model, name="model_ret", backend=ret_backend)
    unc_file = save_model(artifact_dir=artifact_dir, model=unc_model, name="model_unc", backend=unc_backend)
    return {
        "model_ret": ret_file,
        "model_unc": unc_file,
    }


def save_model(artifact_dir: Path, model: Any, name: str, backend: str) -> str:
    if backend != "lightgbm":
        raise ValueError(f"Unsupported model backend: {backend}")
    lgb_path = artifact_dir / f"{name}.lgb"
    model.booster_.save_model(str(lgb_path))
    return str(lgb_path)


def build_model_id(model_name: Optional[str], dataset_path: Path) -> str:
    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    is_labeled_file = dataset_path.name.startswith("labeled_") and dataset_path.suffix == ".parquet"
    dataset_token = dataset_path.parent.name if is_labeled_file else dataset_path.stem
    base = model_name or dataset_token
    safe = sanitize_token(base)
    return f"{safe}_{ts}"


def sanitize_token(value: str) -> str:
    raw = str(value).strip()
    cleaned = "".join(ch if (ch.isalnum() or ch in {"-", "_", "."}) else "_" for ch in raw)
    cleaned = cleaned.strip("._")
    return cleaned or "na"


def feature_hash(feature_columns: List[str]) -> str:
    payload = "|".join(feature_columns).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def now_utc_str() -> str:
    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def git_sha() -> Optional[str]:
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        out = (completed.stdout or "").strip()
        return out or None
    except Exception:
        return None


def write_json(path: Path, payload: Dict[str, Any]):
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        json.dump(json_ready(payload), handle, ensure_ascii=True, indent=2, sort_keys=True)
        handle.write("\n")


def json_ready(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): json_ready(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [json_ready(v) for v in value]
    if isinstance(value, set):
        return [json_ready(v) for v in sorted(value, key=lambda x: str(x))]
    if isinstance(value, list):
        return [json_ready(v) for v in value]
    if isinstance(value, np.ndarray):
        return [json_ready(v) for v in value.tolist()]
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        f = float(value)
        if math.isfinite(f):
            return f
        return None
    if isinstance(value, float):
        if math.isfinite(value):
            return value
        return None
    if hasattr(value, "item"):
        try:
            return json_ready(value.item())
        except Exception:
            pass
    return value
