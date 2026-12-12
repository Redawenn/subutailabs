from typing import Any, Dict

from fastapi import HTTPException, status

from services.shared_contracts.label_engine import (
    LABEL_ENGINE_VERSION,
    LABEL_SCHEMA_VERSION,
    LabelCompileError,
    compile_label_spec,
)


def compile_label_spec_or_422(label_spec: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return compile_label_spec(
            label_spec=label_spec,
            schema_version=LABEL_SCHEMA_VERSION,
            label_engine_version=LABEL_ENGINE_VERSION,
        )
    except LabelCompileError as exc:
        detail: Dict[str, Any] = {"message": exc.message}
        if exc.details:
            detail["details"] = exc.details
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=detail) from exc
