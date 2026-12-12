import json
from typing import Any, Dict, List

from fastapi import HTTPException, status


def _build_type_error(*, subject_label: str, field_name: str, type_label: str) -> str:
    subject = str(subject_label or "").strip()
    if not subject:
        return f"{field_name} must be a {type_label}"
    return f"{subject} {field_name} must be a {type_label}"


def parse_json_dict_strict(raw: Any, *, field_name: str, subject_label: str) -> Dict[str, Any]:
    value = raw
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=_build_type_error(
                    subject_label=subject_label,
                    field_name=field_name,
                    type_label="dict",
                ),
            ) from exc
    if isinstance(value, dict):
        return dict(value)
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=_build_type_error(
            subject_label=subject_label,
            field_name=field_name,
            type_label="dict",
        ),
    )


def parse_json_list_strict(raw: Any, *, field_name: str, subject_label: str) -> List[str]:
    list_label = "list"
    value = raw
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=_build_type_error(
                    subject_label=subject_label,
                    field_name=field_name,
                    type_label=list_label,
                ),
            ) from exc
    if isinstance(value, list):
        return [str(item) for item in value]
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=_build_type_error(
            subject_label=subject_label,
            field_name=field_name,
            type_label=list_label,
        ),
    )


def parse_json_dict_lenient(raw: Any) -> Dict[str, Any]:
    value = raw
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:
            return {}
        if isinstance(value, dict):
            return dict(value)
    return {}
