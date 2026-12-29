"""抓取并缓存上期所不锈钢(SS)与沪镍(NI)期货行情。

数据源：新浪财经期货接口（通过 akshare 封装）。
缓存文件：
  data/futures_contracts.csv  全合约日线
  data/futures_realtime.csv   当前可交易合约实时快照
"""
from __future__ import annotations

import argparse
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import akshare as ak
import pandas as pd

import db

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"

PRODUCTS = {"SS": "不锈钢", "NI": "沪镍"}
# 当前挂牌及历史合约覆盖 2401-2712
CONTRACT_MONTHS = [f"{y}{m:02d}" for y in (24, 25, 26, 27) for m in range(1, 13)]


def fetch_contract(product: str, yymm: str, retries: int = 2) -> pd.DataFrame:
    symbol = f"{product}{yymm}"
    for attempt in range(retries + 1):
        try:
            df = ak.futures_zh_daily_sina(symbol=symbol)
            if df is None or df.empty:
                return pd.DataFrame()
            df = df.copy()
            df["contract"] = symbol
            df["product"] = product
            df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
            return df
        except Exception:
            if attempt < retries:
                time.sleep(0.8 * (attempt + 1))
    return pd.DataFrame()


def fetch_all_contracts(max_workers: int = 6) -> pd.DataFrame:
    tasks = [(p, m) for p in PRODUCTS for m in CONTRACT_MONTHS]
    frames = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(fetch_contract, p, m): f"{p}{m}" for p, m in tasks}
        for fut in as_completed(futures):
            df = fut.result()
            if not df.empty:
                frames.append(df)
    if not frames:
        raise RuntimeError("未获取到任何合约行情，请检查网络")
    all_df = pd.concat(frames, ignore_index=True)
    cols = ["product", "contract", "date", "open", "high", "low", "close", "volume", "hold", "settle"]
    all_df = all_df[cols].drop_duplicates(["contract", "date"]).sort_values(["product", "contract", "date"])
    return all_df


def fetch_continuous() -> pd.DataFrame:
    frames = []
    for product in PRODUCTS:
        df = ak.futures_zh_daily_sina(symbol=f"{product}0")
        df = df.copy()
        df["product"] = product
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        frames.append(df)
    out = pd.concat(frames, ignore_index=True)
    out = out[["product", "date", "open", "high", "low", "close", "volume", "hold", "settle"]]
    return out.drop_duplicates(["product", "date"]).sort_values(["product", "date"])


def fetch_realtime() -> pd.DataFrame:
    frames = []
    for key, product in [("不锈钢", "SS"), ("沪镍", "NI")]:
        df = ak.futures_zh_realtime(symbol=key)
        df = df.copy()
        df["product"] = product
        # 去掉连续/指数合约，保留具体月份合约
        df = df[df["symbol"].str.match(rf"^{product}\d{{4}}$")]
        keep = ["product", "symbol", "name", "trade", "presettlement", "open", "high", "low",
                "volume", "position", "tradedate", "ticktime", "bidprice1", "askprice1"]
        frames.append(df[[c for c in keep if c in df.columns]])
    return pd.concat(frames, ignore_index=True)


def main(refresh_realtime: bool = False) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    contracts_path = DATA_DIR / "futures_contracts.csv"
    cont_path = DATA_DIR / "futures_continuous.csv"
    rt_path = DATA_DIR / "futures_realtime.csv"

    if refresh_realtime or not contracts_path.exists():
        print("抓取全合约日线 ...")
        df = fetch_all_contracts()
        df.to_csv(contracts_path, index=False, encoding="utf-8-sig")
        print(f"已保存 {contracts_path.name}: {len(df)} 行, {df['contract'].nunique()} 个合约")
    else:
        print(f"使用缓存 {contracts_path.name}")

    if refresh_realtime or not cont_path.exists():
        print("抓取主力连续日线 ...")
        cont = fetch_continuous()
        cont.to_csv(cont_path, index=False, encoding="utf-8-sig")
        print(f"已保存 {cont_path.name}: {len(cont)} 行")
    else:
        print(f"使用缓存 {cont_path.name}")

    try:
        rt = fetch_realtime()
        rt.to_csv(rt_path, index=False, encoding="utf-8-sig")
        print(f"已更新实时快照 {rt_path.name}: {len(rt)} 个合约")
    except Exception as exc:
        print(f"实时快照抓取失败（保留旧缓存）: {exc}")

    if db.enabled():
        db.sync_futures()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="强制重新抓取日线与实时数据")
    args = parser.parse_args()
    main(refresh_realtime=args.refresh)
