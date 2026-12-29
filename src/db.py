"""PostgreSQL 数据层。

通过项目根目录 .env 的 DATABASE_URL 连接 PostgreSQL，数据统一写入独立
schema（默认 crni，可用 CRNI_DB_SCHEMA 覆盖），避免与库中其他业务表冲突。
本地 CSV / JSON 作为离线缓存保留；配置了 DATABASE_URL 时优先从数据库读取。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import sqlalchemy as sa
from sqlalchemy import text

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

ROOT = Path(__file__).resolve().parents[1]
if load_dotenv is not None:
    load_dotenv(ROOT / ".env", override=False)

DATA_DIR = ROOT / "data"
SCHEMA = os.getenv("CRNI_DB_SCHEMA", "crni")

_engine: sa.Engine | None = None

DATE_COLUMNS = {
    "fundamentals_daily": ["date"],
    "fundamentals_weekly": ["date"],
    "fundamentals_monthly": ["date"],
    "fundamentals_rawmix": ["date"],
    "futures_contracts": ["date"],
    "futures_continuous": ["date"],
}

CSV_TABLES = {
    "fundamentals_daily": DATA_DIR / "fundamentals_daily.csv",
    "fundamentals_weekly": DATA_DIR / "fundamentals_weekly.csv",
    "fundamentals_monthly": DATA_DIR / "fundamentals_monthly.csv",
    "fundamentals_rawmix": DATA_DIR / "fundamentals_rawmix.csv",
    "futures_contracts": DATA_DIR / "futures_contracts.csv",
    "futures_continuous": DATA_DIR / "futures_continuous.csv",
    "futures_realtime": DATA_DIR / "futures_realtime.csv",
}

DOC_PATHS = {
    "latest_snapshot": DATA_DIR / "latest_snapshot.json",
    "strategy_data": ROOT / "output" / "strategy_data.json",
    "nickel_chain": ROOT / "output" / "nickel_chain_data.json",
}


def database_url() -> str | None:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url or url.startswith("postgresql+psycopg://user:"):
        return None
    return url


def enabled() -> bool:
    return database_url() is not None


def get_engine() -> sa.Engine:
    global _engine
    if _engine is None:
        url = database_url()
        if not url:
            raise RuntimeError("未配置 DATABASE_URL（请在项目根目录 .env 中设置）")
        _engine = sa.create_engine(url, pool_pre_ping=True, future=True)
    return _engine


def safe_url() -> str:
    url = database_url()
    if not url:
        return "(未配置)"
    return sa.engine.make_url(url).render_as_string(hide_password=True)


def ensure_schema() -> None:
    with get_engine().begin() as conn:
        conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{SCHEMA}"'))


def _clean_for_db(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[col]):
            out[col] = pd.to_datetime(out[col], errors="coerce")
        elif out[col].dtype == object:
            out[col] = out[col].where(pd.notna(out[col]), None)
    out = out.replace([np.inf, -np.inf], np.nan)
    return out


def replace_table(table: str, df: pd.DataFrame, parse_dates: list[str] | None = None) -> None:
    """整表刷新写入 PostgreSQL（用于全量数据快照）。"""
    ensure_schema()
    out = df.copy()
    for col in parse_dates or []:
        if col in out.columns:
            out[col] = pd.to_datetime(out[col], errors="coerce")
    out = _clean_for_db(out)
    out.to_sql(
        table,
        con=get_engine(),
        schema=SCHEMA,
        if_exists="replace",
        index=False,
        method=None,
        chunksize=2000,
    )


def read_table(table: str, parse_dates: list[str] | None = None) -> pd.DataFrame:
    with get_engine().connect() as conn:
        df = pd.read_sql(text(f'SELECT * FROM "{SCHEMA}"."{table}"'), conn)
    for col in parse_dates or []:
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce")
    return df


def read_table_or_csv(table: str, csv_path: Path, parse_dates: list[str] | None = None) -> pd.DataFrame:
    if enabled():
        try:
            return read_table(table, parse_dates)
        except Exception as exc:
            print(f"[db] 读取 {SCHEMA}.{table} 失败，回退本地缓存: {exc}")
    return pd.read_csv(csv_path, parse_dates=parse_dates)


def write_document(key: str, payload: Any) -> None:
    """写入 JSON 文档表（latest_snapshot / strategy_data / nickel_chain）。"""
    ensure_schema()
    payload_text = json.dumps(payload, ensure_ascii=False, default=_json_default)
    with get_engine().begin() as conn:
        conn.execute(
            text(
                f'''
                CREATE TABLE IF NOT EXISTS "{SCHEMA}".documents (
                    key text PRIMARY KEY,
                    payload jsonb NOT NULL,
                    updated_at timestamptz NOT NULL DEFAULT now()
                )
                '''
            )
        )
        conn.execute(
            text(
                f'''
                INSERT INTO "{SCHEMA}".documents (key, payload, updated_at)
                VALUES (:key, CAST(:payload AS jsonb), now())
                ON CONFLICT (key) DO UPDATE
                SET payload = EXCLUDED.payload, updated_at = now()
                '''
            ),
            {"key": key, "payload": payload_text},
        )


def read_document(key: str) -> Any:
    with get_engine().connect() as conn:
        row = conn.execute(
            text(f'SELECT payload FROM "{SCHEMA}".documents WHERE key = :key'),
            {"key": key},
        ).scalar()
    if row is None:
        raise KeyError(f"documents 中不存在 {key}")
    if isinstance(row, str):
        return json.loads(row)
    return row


def read_document_or_json(key: str, json_path: Path) -> Any:
    if enabled():
        try:
            return read_document(key)
        except Exception as exc:
            print(f"[db] 读取文档 {key} 失败，回退本地缓存: {exc}")
    return json.loads(json_path.read_text(encoding="utf-8"))


def sync_csv(table: str) -> int:
    path = CSV_TABLES[table]
    df = pd.read_csv(path, parse_dates=DATE_COLUMNS.get(table))
    replace_table(table, df)
    return len(df)


def sync_futures() -> None:
    for table in ("futures_contracts", "futures_continuous", "futures_realtime"):
        n = sync_csv(table)
        print(f"[db] {SCHEMA}.{table}: {n} 行")


def sync_fundamentals(daily: pd.DataFrame, weekly: pd.DataFrame, monthly: pd.DataFrame,
                      rawmix: pd.DataFrame, snapshot: dict) -> None:
    for table, df in (
        ("fundamentals_daily", daily),
        ("fundamentals_weekly", weekly),
        ("fundamentals_monthly", monthly),
        ("fundamentals_rawmix", rawmix),
    ):
        replace_table(table, df, parse_dates=["date"])
        print(f"[db] {SCHEMA}.{table}: {len(df)} 行")
    write_document("latest_snapshot", snapshot)
    print(f"[db] {SCHEMA}.documents: latest_snapshot")


def sync_all() -> None:
    """将本地 CSV 与 JSON 快照全量同步到 PostgreSQL。"""
    ensure_schema()
    for table in CSV_TABLES:
        if CSV_TABLES[table].exists():
            n = sync_csv(table)
            print(f"[db] {SCHEMA}.{table}: {n} 行")
    for key, path in DOC_PATHS.items():
        if path.exists():
            write_document(key, json.loads(path.read_text(encoding="utf-8")))
            print(f"[db] {SCHEMA}.documents: {key}")


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return None if (np.isnan(obj) or np.isinf(obj)) else float(obj)
    if isinstance(obj, (pd.Timestamp,)):
        return obj.strftime("%Y-%m-%d")
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")
