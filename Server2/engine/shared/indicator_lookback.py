from services.shared_contracts.indicator_catalog import resolve_indicator_lookback


def builtin_lookback(builtin_key: str, params: dict) -> int:
    return int(resolve_indicator_lookback(builtin_key, params))

