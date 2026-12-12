import asyncio
import os
from pathlib import Path
from typing import List, Optional

import asyncpg
from dotenv import load_dotenv


def _load_env() -> None:
    repo_root = Path(__file__).resolve().parent
    backend_root = repo_root / "Server1" / "backend"
    load_dotenv(backend_root / ".env", override=False)
    load_dotenv(repo_root / ".env", override=False)


def _safe_str(value: object) -> str:
    if value is None:
        return "-"
    return str(value)


def _prompt(text: str, *, default: Optional[str] = None) -> str:
    suffix = f" [{default}]" if default is not None else ""
    raw = input(f"{text}{suffix}: ").strip()
    if raw:
        return raw
    return default or ""


async def _list_recent_users(conn: asyncpg.Connection) -> List[asyncpg.Record]:
    rows = await conn.fetch(
        """
        SELECT
            id::text AS user_id,
            clerk_user_id,
            email,
            display_name,
            created_at,
            updated_at
        FROM users
        ORDER BY updated_at DESC NULLS LAST, created_at DESC
        LIMIT 10
        """
    )
    return list(rows)


async def _is_admin(conn: asyncpg.Connection, *, user_id: str) -> bool:
    value = await conn.fetchval(
        """
        SELECT is_active
        FROM admin_users
        WHERE user_id = $1::uuid
        """,
        user_id,
    )
    return bool(value)


async def _set_admin(conn: asyncpg.Connection, *, user_id: str, is_active: bool, note: Optional[str]) -> None:
    note_value = (note or "").strip() or None
    await conn.execute(
        """
        INSERT INTO admin_users (user_id, is_active, note)
        VALUES ($1::uuid, $2::boolean, $3::text)
        ON CONFLICT (user_id)
        DO UPDATE SET
            is_active = EXCLUDED.is_active,
            note = COALESCE(EXCLUDED.note, admin_users.note)
        """,
        user_id,
        bool(is_active),
        note_value,
    )


async def _run() -> None:
    _load_env()
    database_url = os.getenv("DATABASE_URL", "").strip()
    if not database_url:
        raise SystemExit("DATABASE_URL not found. Check the Server1/backend/.env file.")

    conn = await asyncpg.connect(dsn=database_url)
    try:
        users = await _list_recent_users(conn)
        if not users:
            raise SystemExit("No records found in the users table.")

        print("\nRecent users (most recent first):")
        for idx, row in enumerate(users, start=1):
            print(
                f"{idx}. id={row['user_id']} | email={_safe_str(row['email'])} | "
                f"name={_safe_str(row['display_name'])} | clerk={_safe_str(row['clerk_user_id'])}"
            )

        selected_index_raw = _prompt("Select a user (number)", default="1")
        try:
            selected_index = int(selected_index_raw)
        except ValueError:
            raise SystemExit("Invalid selection.")
        if selected_index < 1 or selected_index > len(users):
            raise SystemExit("Selection out of range.")

        selected = users[selected_index - 1]
        user_id = str(selected["user_id"])

        currently_admin = await _is_admin(conn, user_id=user_id)
        print(
            f"\nSelected user: {user_id}\n"
            f"Email: {_safe_str(selected['email'])}\n"
            f"Current admin status: {'ADMIN' if currently_admin else 'NOT ADMIN'}\n"
        )

        print("Choose an action:")
        print("1) Make admin")
        print("2) Remove admin rights")
        print("0) Exit")
        action = _prompt("Choice", default="0")

        if action == "0":
            print("Action canceled.")
            return
        if action not in {"1", "2"}:
            raise SystemExit("Invalid action choice.")

        note = _prompt("Optional note (may be left empty)", default="")
        if action == "1":
            await _set_admin(conn, user_id=user_id, is_active=True, note=note)
            print("Done: the user is now an admin.")
        else:
            await _set_admin(conn, user_id=user_id, is_active=False, note=note)
            print("Done: the user's admin rights were removed.")

        updated_state = await _is_admin(conn, user_id=user_id)
        print(f"Current status: {'ADMIN' if updated_state else 'NOT ADMIN'}")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(_run())
