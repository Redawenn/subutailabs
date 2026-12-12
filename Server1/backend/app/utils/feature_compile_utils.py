from typing import Any, Dict

from fastapi import HTTPException, status

from services.shared_contracts.feature_engine import (
    FEATURE_OP_CATALOG_VERSION,
    FEATURE_SCHEMA_VERSION,
    FeatureCompileError,
    compile_feature_plan,
)


def compile_feature_plan_or_422(feature_mode: str, ui_spec: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return compile_feature_plan(
            feature_mode=feature_mode,
            feature_plan_ui_spec=ui_spec,
            schema_version=FEATURE_SCHEMA_VERSION,
            op_catalog_version=FEATURE_OP_CATALOG_VERSION,
        )
    except FeatureCompileError as exc:
        detail: Dict[str, Any] = {"message": exc.message}
        if exc.details:
            detail["details"] = exc.details
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail) from exc

