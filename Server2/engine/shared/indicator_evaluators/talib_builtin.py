from typing import Any

import pandas as pd

try:
    import talib  # type: ignore
except Exception as exc:  # pragma: no cover
    talib = None
    _IMPORT_ERROR = exc
else:
    _IMPORT_ERROR = None


def _require_talib():
    if talib is None:
        raise ValueError(f"TA-Lib unavailable: {_IMPORT_ERROR}")


def evaluate_talib_builtin(*, builtin_key: str, params: dict[str, Any], output: str | None, frame: pd.DataFrame) -> pd.Series:
    _require_talib()
    key = str(builtin_key or "").strip().lower()
    p = dict(params or {})
    close = pd.to_numeric(frame["price_close"], errors="coerce").to_numpy(dtype="float64")
    high = pd.to_numeric(frame["price_high"], errors="coerce").to_numpy(dtype="float64") if "price_high" in frame.columns else None
    low = pd.to_numeric(frame["price_low"], errors="coerce").to_numpy(dtype="float64") if "price_low" in frame.columns else None
    volume = pd.to_numeric(frame["price_volume"], errors="coerce").to_numpy(dtype="float64") if "price_volume" in frame.columns else None

    if key == "rsi":
        out = talib.RSI(close, timeperiod=int(p["period"]))
    elif key == "ema":
        out = talib.EMA(close, timeperiod=int(p["period"]))
    elif key == "sma":
        out = talib.SMA(close, timeperiod=int(p["period"]))
    elif key == "wma":
        out = talib.WMA(close, timeperiod=int(p["period"]))
    elif key == "atr":
        out = talib.ATR(high, low, close, timeperiod=int(p["period"]))
    elif key == "natr":
        out = talib.NATR(high, low, close, timeperiod=int(p["period"]))
    elif key == "adx":
        out = talib.ADX(high, low, close, timeperiod=int(p["period"]))
    elif key == "cci":
        out = talib.CCI(high, low, close, timeperiod=int(p["period"]))
    elif key == "mfi":
        out = talib.MFI(high, low, close, volume, timeperiod=int(p["period"]))
    elif key == "obv":
        out = talib.OBV(close, volume)
    elif key == "roc":
        out = talib.ROC(close, timeperiod=int(p["period"]))
    elif key == "mom":
        out = talib.MOM(close, timeperiod=int(p["period"]))
    elif key == "willr":
        out = talib.WILLR(high, low, close, timeperiod=int(p["period"]))
    elif key == "stoch":
        slowk, slowd = talib.STOCH(high, low, close, fastk_period=int(p["fastk_period"]), slowk_period=int(p["slowk_period"]), slowd_period=int(p["slowd_period"]))
        out = slowd if str(output or "slowk").lower() == "slowd" else slowk
    elif key == "stochrsi":
        fastk, fastd = talib.STOCHRSI(close, timeperiod=int(p["timeperiod"]), fastk_period=int(p["fastk_period"]), fastd_period=int(p["fastd_period"]))
        out = fastd if str(output or "fastk").lower() == "fastd" else fastk
    elif key == "bbands":
        upper, middle, lower = talib.BBANDS(close, timeperiod=int(p["period"]), nbdevup=float(p["nbdevup"]), nbdevdn=float(p["nbdevdn"]))
        pick = str(output or "middle").lower()
        out = upper if pick == "upper" else lower if pick == "lower" else middle
    elif key == "macd":
        macd, signal, hist = talib.MACD(close, fastperiod=int(p["fastperiod"]), slowperiod=int(p["slowperiod"]), signalperiod=int(p["signalperiod"]))
        pick = str(output or "macd").lower()
        out = signal if pick == "signal" else hist if pick == "hist" else macd
    elif key == "trix":
        out = talib.TRIX(close, timeperiod=int(p["period"]))
    elif key == "ultosc":
        out = talib.ULTOSC(high, low, close, timeperiod1=int(p["period1"]), timeperiod2=int(p["period2"]), timeperiod3=int(p["period3"]))
    elif key == "adosc":
        out = talib.ADOSC(high, low, close, volume, fastperiod=int(p["fastperiod"]), slowperiod=int(p["slowperiod"]))
    else:
        raise ValueError(f"Unknown TA-Lib built-in indicator: {key}")

    return pd.Series(out, index=frame.index, dtype="float64")

