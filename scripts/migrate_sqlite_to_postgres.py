import argparse
import sys
from typing import Any

from sqlalchemy import Integer, create_engine, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from src.infrastructure.db.models import Base


def migrate_sqlite_to_postgres(
    source_sqlite_url: str,
    target_postgres_url: str,
    *,
    dry_run: bool = False,
) -> dict[str, int]:
    src_engine = create_engine(source_sqlite_url)
    dst_engine = create_engine(target_postgres_url, pool_pre_ping=True)

    counts: dict[str, int] = {}
    try:
        with src_engine.connect() as src_conn, dst_engine.begin() as dst_conn:
            for table in Base.metadata.sorted_tables:
                rows = [dict(r._mapping) for r in src_conn.execute(select(table)).fetchall()]
                counts[table.name] = len(rows)
                if dry_run or not rows:
                    continue

                pk_cols = [c.name for c in table.primary_key.columns]
                stmt: Any = pg_insert(table).values(rows)
                if pk_cols:
                    stmt = stmt.on_conflict_do_nothing(index_elements=pk_cols)
                dst_conn.execute(stmt)

                for col in table.primary_key.columns:
                    if isinstance(col.type, Integer) and col.autoincrement:
                        seq_name = dst_conn.execute(
                            text("SELECT pg_get_serial_sequence(:tbl, :col)"),
                            {"tbl": table.name, "col": col.name},
                        ).scalar()
                        if seq_name:
                            dst_conn.execute(
                                text(
                                    f"SELECT setval(:seq, COALESCE((SELECT MAX({col.name}) FROM {table.name}), 1), true)"
                                ),
                                {"seq": seq_name},
                            )
    finally:
        src_engine.dispose()
        dst_engine.dispose()

    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate AAISE data from SQLite to PostgreSQL.")
    parser.add_argument("--source", required=True, help="Source SQLite URL (e.g. sqlite:///./data/aaise.db)")
    parser.add_argument(
        "--target",
        required=True,
        help="Target PostgreSQL URL (e.g. postgresql+psycopg://aaise:pass@127.0.0.1:5432/aaise)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Inspect row counts without writing to target")
    args = parser.parse_args(argv)

    counts = migrate_sqlite_to_postgres(args.source, args.target, dry_run=args.dry_run)
    total = sum(counts.values())
    mode = "DRY-RUN" if args.dry_run else "MIGRATED"
    print(f"[{mode}] Tables inspected: {len(counts)}, total rows: {total}")
    for table_name, count in counts.items():
        if count > 0:
            print(f"  - {table_name}: {count} row(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
