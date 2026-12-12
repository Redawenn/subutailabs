import unittest

from fastapi import HTTPException

from app.utils.run_access import ensure_run_exists_and_owned_or_404_403


class _FakeConn:
    def __init__(self, row):
        self._row = row

    async def fetchrow(self, _query, _run_id):
        return self._row


class RunAccessTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_run_404(self):
        conn = _FakeConn(None)
        with self.assertRaises(HTTPException) as ctx:
            await ensure_run_exists_and_owned_or_404_403(conn, "run-1", "user-1")
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(ctx.exception.detail, "Run not found")

    async def test_owner_mismatch_403(self):
        conn = _FakeConn({"id": "run-1", "user_id": "user-2", "status": "queued"})
        with self.assertRaises(HTTPException) as ctx:
            await ensure_run_exists_and_owned_or_404_403(conn, "run-1", "user-1")
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.detail, "This run does not belong to you")

    async def test_owner_match_returns_row(self):
        row = {"id": "run-1", "user_id": "user-1", "status": "running"}
        conn = _FakeConn(row)
        out = await ensure_run_exists_and_owned_or_404_403(conn, "run-1", "user-1")
        self.assertEqual(out, row)


if __name__ == "__main__":
    unittest.main()

