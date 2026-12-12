import argparse
import asyncio
import os
import re
from pathlib import Path
from typing import List

import asyncpg
from dotenv import load_dotenv


CREATE_TABLE_PATTERN = re.compile(
    r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+([A-Za-z_][A-Za-z0-9_]*)",
    re.IGNORECASE,
)


def _resolve_default_schema_path() -> Path:
    return Path(__file__).resolve().parents[1] / "db" / "schema.sql"


def _load_env():
    service_root = Path(__file__).resolve().parents[1]
    load_dotenv(service_root / ".env", override=False)
    load_dotenv(Path.cwd() / ".env", override=False)


def _extract_table_names(schema_sql: str) -> List[str]:
    names: List[str] = []
    seen: set[str] = set()
    for match in CREATE_TABLE_PATTERN.finditer(schema_sql):
        table_name = str(match.group(1) or "").strip()
        if not table_name:
            continue
        if table_name in seen:
            continue
        seen.add(table_name)
        names.append(table_name)
    return names


def _quote_ident(identifier: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", identifier):
        raise RuntimeError(f"Invalid table name: {identifier}")
    return f'"{identifier}"'


async def _reset_schema(database_url: str, schema_path: Path, dry_run: bool):
    schema_sql = schema_path.read_text(encoding="utf-8")
    table_names = _extract_table_names(schema_sql)
    if not table_names:
        raise RuntimeError("No CREATE TABLE IF NOT EXISTS found in schema.sql")

    drop_order = list(reversed(table_names))
    statements = [f"DROP TABLE IF EXISTS {_quote_ident(name)} CASCADE;" for name in drop_order]

    if dry_run:
        for sql in statements:
            print(sql)
        return

    conn = await asyncpg.connect(dsn=database_url)
    try:
        async with conn.transaction():
            for sql in statements:
                await conn.execute(sql)
    finally:
        await conn.close()

    print("Dropped tables:")
    for name in drop_order:
        print(f"- {name}")


def main():
    _load_env()
    parser = argparse.ArgumentParser(
        description="Drop all tables declared by Server1 schema.sql (clean reset helper)"
    )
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
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print DROP statements without executing",
    )
    args = parser.parse_args()

    database_url = args.database_url.strip()
    if not database_url:
        raise SystemExit("DATABASE_URL is required")

    schema_path = Path(args.schema_path).resolve()
    if not schema_path.exists():
        raise SystemExit(f"Schema file not found: {schema_path}")

    asyncio.run(
        _reset_schema(
            database_url=database_url,
            schema_path=schema_path,
            dry_run=bool(args.dry_run),
        )
    )
    if args.dry_run:
        print("Dry run completed.")
    else:
        print(f"Schema reset completed: {schema_path}")


if __name__ == "__main__":
    main()
