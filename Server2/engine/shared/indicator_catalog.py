from services.shared_contracts.indicator_catalog import INDICATOR_CATALOG


def indicator_required_fields(builtin_key: str) -> list[str]:
    spec = INDICATOR_CATALOG.get(str(builtin_key or "").strip().lower()) or {}
    return [str(x) for x in list(spec.get("required_fields") or [])]

