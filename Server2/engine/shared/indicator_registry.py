from typing import Any

import pandas as pd

from .indicator_evaluators import evaluate_talib_builtin


def evaluate_builtin_indicator(*, builtin_key: str, builtin_params: dict[str, Any], builtin_output: str | None, frame: pd.DataFrame) -> pd.Series:
    return evaluate_talib_builtin(
        builtin_key=builtin_key,
        params=builtin_params,
        output=builtin_output,
        frame=frame,
    )

