import argparse
import asyncio
import os
from pathlib import Path

import asyncpg
from dotenv import load_dotenv


def _resolve_default_schema_path() -> Path:
    return Path(__file__).resolve().parents[1] / "db" / "schema.sql"


def _load_env():
    service_root = Path(__file__).resolve().parents[1]
    load_dotenv(service_root / ".env", override=False)
    load_dotenv(Path.cwd() / ".env", override=False)


async def _apply_schema(database_url: str, schema_path: Path):
    sql = schema_path.read_text(encoding="utf-8")
    conn = await asyncpg.connect(dsn=database_url)
    try:
        await conn.execute(sql)
    finally:
        await conn.close()


def main():
    _load_env()
    parser = argparse.ArgumentParser(description="Apply Server1 schema.sql to Postgres")
    parser.add_argument(
        "--database-url",
        type=str,
        default=os.getenv("DATABASE_URL", "").strip(),
        help="Postgres DSN (defaults to DATABASE_URL env)",
    )
    parser.add_argument(
        "--schema-path",
        type=str,
        default=str(_resolve_default_schema_path()),
        help="Path to schema.sql",
    )
    args = parser.parse_args()

    database_url = args.database_url.strip()
    if not database_url:
        raise SystemExit("DATABASE_URL is required")

    schema_path = Path(args.schema_path).resolve()
    if not schema_path.exists():
        raise SystemExit(f"Schema file not found: {schema_path}")

    asyncio.run(_apply_schema(database_url, schema_path))
    print(f"Schema applied: {schema_path}")


if __name__ == "__main__":
    main()
