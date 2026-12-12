from typing import Any, Dict, List, Optional


INDICATOR_CATALOG_VERSION = 1


def _param(name: str, *, kind: str, default: Any, minimum: Optional[float] = None, maximum: Optional[float] = None, options: Optional[List[str]] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"name": name, "type": kind, "default": default}
    if minimum is not None:
        out["min"] = minimum
    if maximum is not None:
        out["max"] = maximum
    if options is not None:
        out["options"] = list(options)
    return out


INDICATOR_CATALOG: Dict[str, Dict[str, Any]] = {
    "rsi": {"label": "RSI", "category": "Momentum", "formula": "RSI = 100 - 100 / (1 + RS(n))", "source_groups": ["aggtrade"], "required_fields": ["price_close"], "params": [_param("period", kind="int", default=14, minimum=1, maximum=5000)]},
    "ema": {"label": "EMA", "category": "Trend", "formula": "EMA(n) = ema(close, n)", "source_groups": ["aggtrade"], "required_fields": ["price_close"], "params": [_param("period", kind="int", default=20, minimum=1, maximum=5000)]},
    "sma": {"label": "SMA", "category": "Trend", "formula": "SMA(n) = rol_mean(close, n)", "source_groups": ["aggtrade"], "required_fields": ["price_close"], "params": [_param("period", kind="int", default=20, minimum=1, maximum=5000)]},
    "wma": {"label": "WMA", "category": "Trend", "formula": "WMA(n) = weighted_mean(close, n)", "source_groups": ["aggtrade"], "required_fields": ["price_close"], "params": [_param("period", kind="int", default=20, minimum=1, maximum=5000)]},
    "atr": {"label": "ATR", "category": "Volatility", "formula": "ATR(n) = rol_mean(TR, n)", "source_groups": ["aggtrade"], "required_fields": ["price_high", "price_low", "price_close"], "params": [_param("period", kind="int", default=14, minimum=1, maximum=5000)]},
    "natr": {"label": "NATR", "category": "Volatility", "formula": "NATR(n) = 100 * ATR(n) / close", "source_groups": ["aggtrade"], "required_fields": ["price_high", "price_low", "price_close"], "params": [_param("period", kind="int", default=14, minimum=1, maximum=5000)]},
    "adx": {"label": "ADX", "category": "Trend", "formula": "ADX(n) = RMA(DX, n)", "source_groups": ["aggtrade"], "required_fields": ["price_high", "price_low", "price_close"], "params": [_param("period", kind="int", default=14, minimum=1, maximum=5000)]},
    "cci": {"label": "CCI", "category": "Momentum", "formula": "CCI(n) = (TP - SMA(TP,n)) / (0.015 * MAD(TP,n))", "source_groups": ["aggtrade"], "required_fields": ["price_high", "price_low", "price_close"], "params": [_param("period", kind="int", default=14, minimum=1, maximum=5000)]},
    "mfi": {"label": "MFI", "category": "Volume", "formula": "MFI(n) = 100 - 100 / (1 + PMF(n)/NMF(n))", "source_groups": ["aggtrade"], "required_fields": ["price_high", "price_low", "price_close", "price_volume"], "params": [_param("period", kind="int", default=14, minimum=1, maximum=5000)]},
    "obv": {"label": "OBV", "category": "Volume", "formula": "OBV(close, volume)", "source_groups": ["aggtrade"], "required_fields": ["price_close", "price_volume"], "params": []},
    "roc": {"label": "ROC", "category": "Momentum", "formula": "ROC(n)", "source_groups": ["aggtrade"], "required_fields": ["price_close"], "params": [_param("period", kind="int", default=10, minimum=1, maximum=5000)]},
    "mom": {"label": "MOM", "category": "Momentum", "formula": "MOM(n)", "source_groups": ["aggtrade"], "required_fields": ["price_close"], "params": [_param("period", kind="int", default=10, minimum=1, maximum=5000)]},
    "willr": {"label": "WILLR", "category": "Momentum", "formula": "WILLR(n)", "source_groups": ["aggtrade"], "required_fields": ["price_high", "price_low", "price_close"], "params": [_param("period", kind="int", default=14, minimum=1, maximum=5000)]},
    "stoch": {"label": "STOCH", "category": "Momentum", "formula": "%K = 100*(C-LL)/(HH-LL), %D = SMA(%K,d)", "source_groups": ["aggtrade"], "required_fields": ["price_high", "price_low", "price_close"], "params": [_param("fastk_period", kind="int", default=14, minimum=1, maximum=5000), _param("slowk_period", kind="int", default=3, minimum=1, maximum=5000), _param("slowd_period", kind="int", default=3, minimum=1, maximum=5000)], "outputs": ["slowk", "slowd"], "default_output": "slowk"},
    "stochrsi": {"label": "STOCHRSI", "category": "Momentum", "formula": "StochRSI = (RSI-LL(RSI))/(HH(RSI)-LL(RSI))", "source_groups": ["aggtrade"], "required_fields": ["price_close"], "params": [_param("timeperiod", kind="int", default=14, minimum=1, maximum=5000), _param("fastk_period", kind="int", default=5, minimum=1, maximum=5000), _param("fastd_period", kind="int", default=3, minimum=1, maximum=5000)], "outputs": ["fastk", "fastd"], "default_output": "fastk"},
    "bbands": {"label": "BBANDS", "category": "Volatility", "formula": "BBANDS(n, up, down)", "source_groups": ["aggtrade"], "required_fields": ["price_close"], "params": [_param("period", kind="int", default=20, minimum=1, maximum=5000), _param("nbdevup", kind="float", default=2.0, minimum=0.0, maximum=20.0), _param("nbdevdn", kind="float", default=2.0, minimum=0.0, maximum=20.0)], "outputs": ["upper", "middle", "lower"], "default_output": "middle"},
    "macd": {"label": "MACD", "category": "Trend", "formula": "MACD = EMA(fast)-EMA(slow), Signal = EMA(MACD,signal)", "source_groups": ["aggtrade"], "required_fields": ["price_close"], "params": [_param("fastperiod", kind="int", default=12, minimum=1, maximum=5000), _param("slowperiod", kind="int", default=26, minimum=1, maximum=5000), _param("signalperiod", kind="int", default=9, minimum=1, maximum=5000)], "outputs": ["macd", "signal", "hist"], "default_output": "macd"},
    "trix": {"label": "TRIX", "category": "Trend", "formula": "TRIX(n)", "source_groups": ["aggtrade"], "required_fields": ["price_close"], "params": [_param("period", kind="int", default=30, minimum=1, maximum=5000)]},
    "ultosc": {"label": "ULTOSC", "category": "Momentum", "formula": "ULTOSC = weighted avg of BP/TR over p1,p2,p3", "source_groups": ["aggtrade"], "required_fields": ["price_high", "price_low", "price_close"], "params": [_param("period1", kind="int", default=7, minimum=1, maximum=5000), _param("period2", kind="int", default=14, minimum=1, maximum=5000), _param("period3", kind="int", default=28, minimum=1, maximum=5000)]},
    "adosc": {"label": "ADOSC", "category": "Volume", "formula": "ADOSC = EMA(ADL, fast) - EMA(ADL, slow)", "source_groups": ["aggtrade"], "required_fields": ["price_high", "price_low", "price_close", "price_volume"], "params": [_param("fastperiod", kind="int", default=3, minimum=1, maximum=5000), _param("slowperiod", kind="int", default=10, minimum=1, maximum=5000)]},
}


def list_indicator_catalog() -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for key in sorted(INDICATOR_CATALOG.keys()):
        item = dict(INDICATOR_CATALOG[key])
        item["key"] = key
        out.append(item)
    return out


def resolve_indicator_params(builtin_key: str, raw_params: Any) -> Dict[str, Any]:
    key = str(builtin_key or "").strip().lower()
    if key not in INDICATOR_CATALOG:
        raise ValueError(f"Unknown built-in indicator: {key}")
    spec = INDICATOR_CATALOG[key]
    params = raw_params if isinstance(raw_params, dict) else {}
    resolved: Dict[str, Any] = {}
    for param in list(spec.get("params") or []):
        name = str(param["name"])
        kind = str(param["type"])
        value = params.get(name, param.get("default"))
        if kind == "int":
            try:
                parsed = int(value)
            except Exception as exc:
                raise ValueError(f"{key}.{name} must be int") from exc
            min_v = param.get("min")
            max_v = param.get("max")
            if min_v is not None and parsed < int(min_v):
                raise ValueError(f"{key}.{name} must be >= {int(min_v)}")
            if max_v is not None and parsed > int(max_v):
                raise ValueError(f"{key}.{name} must be <= {int(max_v)}")
            resolved[name] = parsed
        elif kind == "float":
            try:
                parsed_f = float(value)
            except Exception as exc:
                raise ValueError(f"{key}.{name} must be float") from exc
            min_v = param.get("min")
            max_v = param.get("max")
            if min_v is not None and parsed_f < float(min_v):
                raise ValueError(f"{key}.{name} must be >= {float(min_v)}")
            if max_v is not None and parsed_f > float(max_v):
                raise ValueError(f"{key}.{name} must be <= {float(max_v)}")
            resolved[name] = parsed_f
        else:
            resolved[name] = value
    return resolved


def resolve_indicator_output(builtin_key: str, raw_output: Any) -> Optional[str]:
    key = str(builtin_key or "").strip().lower()
    if key not in INDICATOR_CATALOG:
        raise ValueError(f"Unknown built-in indicator: {key}")
    spec = INDICATOR_CATALOG[key]
    outputs = list(spec.get("outputs") or [])
    if not outputs:
        return None
    output = str(raw_output or spec.get("default_output") or outputs[0]).strip().lower()
    normalized = [str(x).strip().lower() for x in outputs]
    if output not in normalized:
        raise ValueError(f"{key}.output must be one of {normalized}")
    return output


def resolve_indicator_lookback(builtin_key: str, params: Dict[str, Any]) -> int:
    key = str(builtin_key or "").strip().lower()
    p = dict(params or {})
    if key in {"rsi", "ema", "sma", "wma", "atr", "natr", "adx", "cci", "mfi", "willr", "trix"}:
        return int(p.get("period", 14))
    if key in {"roc", "mom"}:
        return int(p.get("period", 10)) + 1
    if key == "obv":
        return 1
    if key == "stoch":
        return max(int(p.get("fastk_period", 14)), int(p.get("slowk_period", 3)) + int(p.get("slowd_period", 3)))
    if key == "stochrsi":
        return int(p.get("timeperiod", 14)) + max(int(p.get("fastk_period", 5)), int(p.get("fastd_period", 3)))
    if key == "bbands":
        return int(p.get("period", 20))
    if key == "macd":
        return max(int(p.get("fastperiod", 12)), int(p.get("slowperiod", 26))) + int(p.get("signalperiod", 9)
        )
    if key == "ultosc":
        return max(int(p.get("period1", 7)), int(p.get("period2", 14)), int(p.get("period3", 28)))
    if key == "adosc":
        return max(int(p.get("fastperiod", 3)), int(p.get("slowperiod", 10)))
    return 1
