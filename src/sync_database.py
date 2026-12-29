"""初始化/同步 PostgreSQL 数据仓库（schema: crni）。"""
from __future__ import annotations

import sys

from sqlalchemy import text

from db import SCHEMA, enabled, ensure_schema, get_engine, safe_url, sync_all


def main() -> None:
    if not enabled():
        print("未配置 DATABASE_URL，无法同步数据库")
        sys.exit(1)
    print(f"目标库: {safe_url()} | schema: {SCHEMA}")
    ensure_schema()
    with get_engine().connect() as conn:
        db, user, ver = conn.execute(
            text("SELECT current_database(), current_user, version()")
        ).one()
    print(f"已连接: database={db} user={user} | {ver.split(',')[0]}")
    sync_all()
    with get_engine().connect() as conn:
        print("\n表行数 / 最新日期:")
        for table, key in (
            ("fundamentals_daily", "date"),
            ("fundamentals_weekly", "date"),
            ("fundamentals_monthly", "date"),
            ("fundamentals_rawmix", "date"),
            ("futures_contracts", "date"),
            ("futures_continuous", "date"),
            ("futures_realtime", "tradedate"),
        ):
            cnt, mx = conn.execute(
                text(f'SELECT count(*), max("{key}"::text) FROM "{SCHEMA}"."{table}"')
            ).one()
            print(f"  {SCHEMA}.{table:22s} {cnt:>7d} 行  最新={mx}")
        docs = conn.execute(
            text(f'SELECT key, updated_at FROM "{SCHEMA}".documents ORDER BY key')
        ).all()
        print("文档:", ", ".join(f"{k}@{t}" for k, t in docs))


if __name__ == "__main__":
    main()
