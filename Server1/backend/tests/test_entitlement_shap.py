import unittest

from fastapi import HTTPException

from app.services.entitlements import EntitlementContext, ensure_shap_request_allowed


def _ctx(*, plan_key: str, allow_shap: bool) -> EntitlementContext:
    return EntitlementContext(
        user_id="00000000-0000-0000-0000-000000000001",
        plan_key=plan_key,
        plan_name=plan_key.title(),
        limits={"monthly_run_limit": 1},
        capabilities={"allow_shap": allow_shap},
        monthly_usage={},
        current_period_utc="2026-05",
    )


class EnsureShapRequestAllowedTests(unittest.TestCase):
    def test_non_pro_shap_request_is_rejected(self):
        with self.assertRaises(HTTPException) as context:
            ensure_shap_request_allowed(_ctx(plan_key="starter", allow_shap=False), shap_enabled=True)
        self.assertEqual(context.exception.status_code, 403)
        detail = context.exception.detail
        self.assertEqual(detail.get("code"), "CAPABILITY_FORBIDDEN")
        self.assertEqual(detail.get("limit_key"), "allow_shap")

    def test_pro_shap_request_is_allowed(self):
        ensure_shap_request_allowed(_ctx(plan_key="pro", allow_shap=True), shap_enabled=True)

    def test_disabled_shap_request_is_noop(self):
        ensure_shap_request_allowed(_ctx(plan_key="starter", allow_shap=False), shap_enabled=False)


if __name__ == "__main__":
    unittest.main()
