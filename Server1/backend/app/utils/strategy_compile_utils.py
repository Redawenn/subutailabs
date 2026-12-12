from typing import Any, Dict, List

from fastapi import HTTPException, status

from services.shared_contracts.strategy_engine import (
    STRATEGY_OP_CATALOG_VERSION,
    STRATEGY_SCHEMA_VERSION,
    StrategyCompileError,
    compile_strategy,
)


def compile_strategy_or_422(
    *,
    feature_columns: List[str],
    direction: str,
    entry_rules: List[Dict[str, Any]],
    exit_rules: List[Dict[str, Any]],
    max_entry_rules: int = 10000,
    max_exit_rules: int = 10000,
    max_conditions_per_rule: int = 10000,
    max_total_conditions: int = 100000,
) -> Dict[str, Any]:
    try:
        return compile_strategy(
            feature_columns=feature_columns,
            direction=direction,
            entry_rules=entry_rules,
            exit_rules=exit_rules,
            schema_version=STRATEGY_SCHEMA_VERSION,
            op_catalog_version=STRATEGY_OP_CATALOG_VERSION,
            max_entry_rules=max_entry_rules,
            max_exit_rules=max_exit_rules,
            max_conditions_per_rule=max_conditions_per_rule,
            max_total_conditions=max_total_conditions,
        )
    except StrategyCompileError as exc:
        detail: Dict[str, Any] = {"message": exc.message}
        if exc.details:
            detail["details"] = exc.details
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail) from exc
