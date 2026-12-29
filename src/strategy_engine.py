"""铬镍不锈钢交易策略引擎。

输出三类策略的研究结果：
  1. 单边：趋势 + 期限结构 + 基差/估值 + 基本面 的复合打分
  2. 跨月：相邻合约价差 z-score 均值回归 + 持有成本对比
  3. 跨品种：SS/NI 滚动对冲比价、SS 镍铬成本锚、NPI-NI 折算价差

所有信号均使用 t 日及之前可得数据，收益从 t+1 日开始计算，避免未来函数。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from calendar_engine import build_calendar_v2

import db

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
OUT_DIR = ROOT / "output"

TRADING_DAYS = 252
FULL_CARRY = {"SS": 0.07, "NI": 0.06}  # 资金成本+仓储保险等年化持有成本估计
COST_SPREAD = {"SS": 10.0, "NI": 50.0}  # 价差策略双边合计滑点+手续费（元/吨）
MARGIN_RATE = 0.10
CONTRACT_MULT = {"SS": 5, "NI": 1}  # 吨/手


# ----------------------------------------------------------------------------
# 通用工具
# ----------------------------------------------------------------------------
def rolling_z(s: pd.Series, window: int, min_periods: int | None = None) -> pd.Series:
    mp = min_periods or max(10, window // 2)
    mean = s.rolling(window, min_periods=mp).mean()
    std = s.rolling(window, min_periods=mp).std()
    return (s - mean) / std.replace(0, np.nan)


def safe_tanh(x):
    return np.tanh(np.clip(x, -5, 5))


def fmt_date(idx):
    return pd.Timestamp(idx).strftime("%Y-%m-%d")


def arr(values, nd=2):
    out = []
    for v in np.asarray(values, dtype=float):
        if np.isnan(v) or np.isinf(v):
            out.append(None)
        else:
            out.append(round(float(v), nd))
    return out


def perf_stats(daily_ret: pd.Series, exposure: pd.Series | None = None, trades: int | None = None,
               benchmark_ret: pd.Series | None = None) -> dict:
    r = daily_ret.fillna(0.0)
    n = len(r)
    if n == 0:
        return {}
    eq = (1 + r).cumprod()
    total = eq.iloc[-1] - 1
    ann_ret = (1 + total) ** (TRADING_DAYS / n) - 1 if total > -1 else -1
    vol = r.std() * math.sqrt(TRADING_DAYS)
    sharpe = (r.mean() / r.std() * math.sqrt(TRADING_DAYS)) if r.std() > 0 else 0
    mdd = (eq / eq.cummax() - 1).min()
    active = r[r != 0]
    win = float((active > 0).mean()) if len(active) else 0
    stats = {
        "ann_ret": round(float(ann_ret) * 100, 2),
        "total_ret": round(float(total) * 100, 2),
        "ann_vol": round(float(vol) * 100, 2),
        "sharpe": round(float(sharpe), 2),
        "max_dd": round(float(mdd) * 100, 2),
        "win_rate": round(win * 100, 1),
        "days": int(n),
        "trades": trades,
    }
    if exposure is not None:
        stats["exposure"] = round(float(exposure.abs().mean()) * 100, 1)
    if benchmark_ret is not None:
        b = benchmark_ret.reindex(r.index).fillna(0.0)
        beq = (1 + b).cumprod()
        btotal = beq.iloc[-1] - 1
        bann = (1 + btotal) ** (TRADING_DAYS / max(len(b), 1)) - 1 if btotal > -1 else -1
        bvol = b.std() * math.sqrt(TRADING_DAYS)
        bsharpe = (b.mean() / b.std() * math.sqrt(TRADING_DAYS)) if b.std() > 0 else 0
        stats["bench_ann_ret"] = round(float(bann) * 100, 2)
        stats["bench_max_dd"] = round(float((beq / beq.cummax() - 1).min()) * 100, 2)
        stats["bench_sharpe"] = round(float(bsharpe), 2)
        stats["excess_ann"] = round((float(ann_ret) - float(bann)) * 100, 2)
    return stats


def state_machine_signal(score: pd.Series, entry=0.25, exit_=0.05, flip=0.25) -> pd.Series:
    pos = np.zeros(len(score))
    cur = 0
    for i, s in enumerate(score.values):
        if np.isnan(s):
            cur = 0
        elif cur == 0:
            if s >= entry:
                cur = 1
            elif s <= -entry:
                cur = -1
        elif cur == 1:
            if s <= -flip:
                cur = -1
            elif s < exit_:
                cur = 0
        elif cur == -1:
            if s >= flip:
                cur = 1
            elif s > -exit_:
                cur = 0
        pos[i] = cur
    return pd.Series(pos, index=score.index)


def count_trades(pos: pd.Series) -> int:
    return int((pos.diff().fillna(pos.iloc[0]) != 0).sum())


# ----------------------------------------------------------------------------
# 数据装载
# ----------------------------------------------------------------------------
def load_inputs():
    daily = db.read_table_or_csv("fundamentals_daily", DATA_DIR / "fundamentals_daily.csv", parse_dates=["date"]).sort_values("date")
    weekly = db.read_table_or_csv("fundamentals_weekly", DATA_DIR / "fundamentals_weekly.csv", parse_dates=["date"]).sort_values("date")
    monthly = db.read_table_or_csv("fundamentals_monthly", DATA_DIR / "fundamentals_monthly.csv", parse_dates=["date"]).sort_values("date")
    cont = db.read_table_or_csv("futures_continuous", DATA_DIR / "futures_continuous.csv", parse_dates=["date"]).sort_values(["product", "date"])
    contracts = db.read_table_or_csv("futures_contracts", DATA_DIR / "futures_contracts.csv", parse_dates=["date"]).sort_values(["product", "contract", "date"])
    rt = db.read_table_or_csv("futures_realtime", DATA_DIR / "futures_realtime.csv")
    snap = db.read_document_or_json("latest_snapshot", DATA_DIR / "latest_snapshot.json")

    # 不同指标更新日期不同（部分到12-11、部分到12-09），先短期前值填充再合成
    daily = daily.sort_values("date").reset_index(drop=True)
    daily = daily.ffill(limit=10)

    # 用镍铁+铬铁价格拟合 300 系冷轧成本，用于补齐源表 2026-05 之后缺失的成本序列
    fit_src = daily.dropna(subset=["ss300_cost_model", "npi_high", "fecr_price_north"]).copy()
    fit_src = fit_src[fit_src["date"] >= "2021-01-01"]
    X = np.column_stack([np.ones(len(fit_src)), fit_src["npi_high"] * 100, fit_src["fecr_price_north"]])
    y = fit_src["ss300_cost_model"].values
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    pred = X @ beta
    r2 = 1 - ((y - pred) ** 2).sum() / ((y - y.mean()) ** 2).sum()
    daily["ss300_cost_fit"] = beta[0] + beta[1] * daily["npi_high"] * 100 + beta[2] * daily["fecr_price_north"]
    daily["ss300_margin_fit"] = (daily["ss_spot_304"] - daily["ss300_cost_fit"]) / daily["ss300_cost_fit"]
    cost_model = {
        "coef": [round(float(x), 4) for x in beta],
        "r2": round(float(r2), 4),
        "formula": "300系冷轧成本 = a + b×NPI高镍价×100 + c×高碳铬铁价",
        "sample": f"{fit_src['date'].min().date()} ~ {fit_src['date'].max().date()}，{len(fit_src)} 个交易日",
    }
    return daily, weekly, monthly, cont, contracts, rt, snap, cost_model


# ----------------------------------------------------------------------------
# 期限结构与相邻合约价差
# ----------------------------------------------------------------------------
def build_calendar(product: str, contracts: pd.DataFrame, cont: pd.DataFrame):
    d = contracts[contracts["product"] == product].copy()
    close = d.pivot(index="date", columns="contract", values="close").sort_index()
    volume = d.pivot(index="date", columns="contract", values="volume").sort_index()
    hold = d.pivot(index="date", columns="contract", values="hold").sort_index()
    months = sorted([c for c in close.columns if c.startswith(product)])
    month_num = {c: int(c[2:4]) * 12 + int(c[4:6]) for c in months}
    # 上期所不锈钢/镍最后交易日约为交割月 15 日
    expiry_map = {
        c: pd.Timestamp(year=2000 + int(c[2:4]), month=int(c[4:6]), day=15) for c in months
    }

    # 为滚动主力相邻对预计算各合约 20 日均量
    vol20 = volume.rolling(20, min_periods=5).mean()

    pair_cache = {}

    def get_pair(near, far):
        key = (near, far)
        if key in pair_cache:
            return pair_cache[key]
        common = close.index[close[near].notna() & close[far].notna()]
        if len(common) == 0:
            pair_cache[key] = None
            return None
        sp = (close.loc[common, near] - close.loc[common, far]).astype(float)
        z = rolling_z(sp, 40, 25)
        gap_m = month_num[far] - month_num[near]
        carry = ((close.loc[common, far] / close.loc[common, near]) - 1) * 12 / gap_m
        res = {"near": near, "far": far, "spread": sp, "z": z, "carry": carry,
               "near_close": close.loc[common, near], "far_close": close.loc[common, far]}
        pair_cache[key] = res
        return res

    def backtest_pair(p: dict, liq_ok: pd.Series):
        sp = p["spread"]
        z = p["z"]
        dates = list(sp.index)
        pos = np.zeros(len(sp))
        cur = 0
        for i in range(len(sp)):
            zi = z.iloc[i]
            if not bool(liq_ok.iloc[i]):
                cur = 0
            elif (expiry_map[p["near"]] - sp.index[i]).days <= 12:  # 临近近月交割强制平仓
                cur = 0
            elif not np.isnan(zi):
                if cur == 0:
                    if zi >= 1.5:
                        cur = -1
                    elif zi <= -1.5:
                        cur = 1
                elif cur == 1:
                    if zi >= -0.3:
                        cur = 0
                elif cur == -1:
                    if zi <= 0.3:
                        cur = 0
            pos[i] = cur
        pos_s = pd.Series(pos, index=sp.index)
        dsp = sp.diff().shift(-1)  # t -> t+1 价差变化
        turn = pos_s.diff().abs().fillna(abs(pos_s.iloc[0]) if len(pos_s) else 0)
        # 合约切换/到期导致的被动平仓成本
        pnl_points = (pos_s * dsp).fillna(0) - turn * COST_SPREAD[product]
        # 保证金占用：两腿各 10%
        margin = MARGIN_RATE * CONTRACT_MULT[product] * (p["near_close"] + p["far_close"])
        ret = pnl_points * CONTRACT_MULT[product] / margin
        stats = perf_stats(ret, exposure=pos_s, trades=count_trades(pos_s))
        stats["total_points"] = round(float(pnl_points.sum()), 1)
        stats["avg_margin"] = round(float(margin.mean()), 0)
        return pos_s, pnl_points, ret, stats

    # 每个相邻对：回测 + 最新指标
    pair_rows = []
    pair_series = {}
    pair_ret_map = {}
    pair_elig_map = {}
    for near, far in zip(months[:-1], months[1:]):
        p = get_pair(near, far)
        if p is None or len(p["spread"]) < 45:
            continue
        if month_num[far] - month_num[near] != 1:
            continue
        near_vol = vol20[near].reindex(p["spread"].index).fillna(0)
        far_vol = vol20[far].reindex(p["spread"].index).fillna(0)
        min_vol = pd.concat([near_vol, far_vol], axis=1).min(axis=1)
        liq_ok = (min_vol >= 300).fillna(False)
        pos_s, pnl_points, ret, stats = backtest_pair(p, liq_ok)
        pair_ret_map[(near, far)] = ret
        pair_elig_map[(near, far)] = liq_ok.astype(float)
        liq = float(min_vol.iloc[-1])
        z_last = float(p["z"].dropna().iloc[-1]) if p["z"].notna().any() else np.nan
        sp_last = float(p["spread"].iloc[-1])
        sp_prev = float(p["spread"].iloc[-2]) if len(p["spread"]) > 1 else sp_last
        carry_last = float(p["carry"].iloc[-1])
        if z_last >= 1.5:
            sig, sig_code = "反套 · 卖近买远", "short"
        elif z_last <= -1.5:
            sig, sig_code = "正套 · 买近卖远", "long"
        else:
            sig, sig_code = "观望", "flat"
        row = {
            "near": near, "far": far,
            "spread": round(sp_last, 1), "spread_chg": round(sp_last - sp_prev, 1),
            "z": round(z_last, 2) if not np.isnan(z_last) else None,
            "signal": sig, "signal_code": sig_code,
            "carry_annual": round(carry_last * 100, 2),
            "full_carry": round(FULL_CARRY[product] * 100, 1),
            "carry_gap": round((FULL_CARRY[product] - carry_last) * 100, 2),
            "liquidity": int(liq),
            "open_interest": int(min(hold[near].dropna().iloc[-1], hold[far].dropna().iloc[-1])),
            "stats": stats,
            "backtest_series": {
                "dates": [fmt_date(x) for x in pos_s.index],
                "equity": arr((1 + ret.fillna(0)).cumprod().values, 4),
                "pnl": arr(pnl_points.cumsum().values, 1),
                "z": arr(p["z"].values, 2),
                "spread": arr(p["spread"].values, 1),
            },
            "latest_pos": int(pos_s.iloc[-1]),
        }
        pair_rows.append(row)
        pair_series[(near, far)] = p

    # 滚动主力相邻对回测：每日选成交量最大的相邻对，切换时重置
    dates = close.index
    selected = []
    cur_pair = None
    for dt in dates:
        cands = []
        for near, far in zip(months[:-1], months[1:]):
            if dt not in close.index or pd.isna(close.at[dt, near]) or pd.isna(close.at[dt, far]):
                continue
            if month_num[far] - month_num[near] != 1:
                continue
            vn = vol20.at[dt, near] if dt in vol20.index else np.nan
            vf = vol20.at[dt, far] if dt in vol20.index else np.nan
            if pd.isna(vn) or pd.isna(vf):
                continue
            score = min(vn, vf)
            if score < 300:
                continue
            # 近月剩余期限约束：距最后交易日至少 15 天
            if (expiry_map[near] - dt).days <= 15:
                continue
            pair_dates = pair_series.get((near, far), {}).get("spread")
            if pair_dates is None or dt not in pair_dates.index:
                continue
            cands.append((score, near, far))
        if not cands:
            selected.append(None)
            cur_pair = None
            continue
        cands.sort(reverse=True)
        best = cands[0]
        if cur_pair:
            for sc, n, f in cands:
                if (n, f) == cur_pair and sc >= 0.75 * best[0]:
                    best = (sc, n, f)
                    break
        cur_pair = (best[1], best[2])
        selected.append(cur_pair)

    # 跨月价差篮子回测：对所有流动性达标的相邻合约对等权配置，取当日有效对均值
    elig_df = pd.DataFrame(pair_elig_map)
    ret_df = pd.DataFrame(pair_ret_map).reindex(columns=elig_df.columns).fillna(0.0)
    active_pairs = elig_df.sum(axis=1).reindex(close.index).fillna(0.0)
    basket_ret = (ret_df.sum(axis=1) / elig_df.sum(axis=1).replace(0, np.nan)).fillna(0.0).reindex(close.index).fillna(0.0)
    mask = (dates >= pd.Timestamp("2024-01-01")) & (dates <= cont[cont["product"] == product]["date"].max())
    basket_ret_v = basket_ret[mask]
    total_trades = 0
    for key, p in pair_series.items():
        pos_tmp = backtest_pair(p, pd.DataFrame(pair_elig_map)[key].astype(bool))[0]
        pos_tmp = pos_tmp[pos_tmp.index >= pd.Timestamp("2024-01-01")]
        total_trades += count_trades(pos_tmp)
    roll_stats = perf_stats(basket_ret_v, trades=total_trades)
    roll_stats["avg_active_pairs"] = round(float(active_pairs[mask].mean()), 2)
    roll_backtest = {
        "dates": [fmt_date(x) for x in basket_ret_v.index],
        "equity": arr((1 + basket_ret_v).cumprod().values, 4),
        "active_pairs": arr(active_pairs[mask].values, 1),
        "stats": roll_stats,
    }

    # 用于单边策略的期限结构序列（滚动相邻对年化升水）
    term_carry = pd.Series(np.nan, index=dates)
    for i, dt in enumerate(dates):
        pair = selected[i]
        if pair is None:
            continue
        p = pair_series.get(pair)
        if p is None or dt not in p["carry"].index:
            continue
        term_carry.loc[dt] = p["carry"].loc[dt]

    # 当前可交易相邻对（按流动性筛选，供看板展示）
    latest_date = max(close.index[close.notna().any(axis=1)])
    current_pairs = []
    for row in pair_rows:
        near, far = row["near"], row["far"]
        if row["liquidity"] < 300:
            continue
        if pd.isna(close.at[latest_date, near]) or pd.isna(close.at[latest_date, far]):
            continue
        current_pairs.append(row)
    current_pairs.sort(key=lambda r: r["liquidity"], reverse=True)

    # 补充分价差历史用于展示（取当前流动性与信号最有代表性的若干对）
    top_pairs = current_pairs[:6]
    for row in top_pairs:
        p = pair_series[(row["near"], row["far"])]
        tail = p["spread"].tail(180)
        ztail = p["z"].reindex(tail.index)
        mean = p["spread"].rolling(40, min_periods=25).mean().reindex(tail.index)
        upper = mean + 1.5 * p["spread"].rolling(40, min_periods=25).std().reindex(tail.index)
        lower = mean - 1.5 * p["spread"].rolling(40, min_periods=25).std().reindex(tail.index)
        row["chart"] = {
            "dates": [fmt_date(x) for x in tail.index],
            "spread": arr(tail.values, 1),
            "mean": arr(mean.values, 1),
            "upper": arr(upper.values, 1),
            "lower": arr(lower.values, 1),
            "z": arr(ztail.values, 2),
        }

    return {
        "pairs": top_pairs,
        "all_pairs_count": len(pair_rows),
        "backtest": roll_backtest,
        "term_carry": term_carry,
    }


# ----------------------------------------------------------------------------
# 单边策略
# ----------------------------------------------------------------------------
def build_outright(product: str, cont: pd.DataFrame, daily: pd.DataFrame, weekly: pd.DataFrame,
                   monthly: pd.DataFrame, term_carry: pd.Series, cost_model: dict):
    df = cont[cont["product"] == product].copy()
    df = df[df["date"] >= "2020-01-01"].sort_values("date").reset_index(drop=True)

    fcols = ["date", "ss_spot_304", "npi_high", "npi_low", "npi_north_cost", "npi_south_cost",
             "npi_north_margin", "npi_south_margin", "fecr_price_north", "fecr_cost_north",
             "fecr_north_margin", "cr_ore_tianjin", "ss300_cost_model", "ss300_cost_fit",
             "ss300_margin_fit"]
    f = daily[[c for c in fcols if c in daily.columns]].copy()
    df = pd.merge_asof(df, f, on="date", direction="backward")

    # 周度库存（仅不锈钢）
    if product == "SS":
        w = weekly[["date", "ss_inv_300"]].dropna().copy()
        w["ss_inv_300_date"] = w["date"]
        w = w.rename(columns={"ss_inv_300": "ss_inv_300_w"})
        df = pd.merge_asof(df, w, on="date", direction="backward")
        df["ss_inv_chg4"] = df["ss_inv_300_w"] - df["ss_inv_300_w"].shift(4)
        age = (df["date"] - df["ss_inv_300_date"]).dt.days
        inv_fresh = age <= 28
        inv_score = np.where(inv_fresh, -safe_tanh(df["ss_inv_chg4"] / 30000.0), 0.0)
    else:
        inv_series = monthly.set_index("date")["npi_inv_total"].dropna()
        inv_mid = monthly.set_index("date")["npi_inv_midhigh"].dropna()
        inv_chg3 = (inv_series - inv_series.shift(3)).rename("npi_inv_chg3")
        inv_yoy = (inv_series / inv_series.shift(12) - 1).rename("npi_inv_yoy")
        inv_feat = pd.concat([inv_series.rename("npi_inv_total"), inv_mid.rename("npi_inv_midhigh"),
                              inv_chg3, inv_yoy], axis=1).reset_index()
        inv_feat["npi_inv_asof_date"] = inv_feat["date"]
        df = pd.merge_asof(df, inv_feat, on="date", direction="backward")
        age = (df["date"] - df["npi_inv_asof_date"]).dt.days
        inv_fresh = (age <= 45).fillna(False)
        raw = 0.5 * safe_tanh(df["npi_inv_chg3"] / 4.0) + 0.5 * safe_tanh(df["npi_inv_yoy"] / 0.30)
        inv_score = np.where(inv_fresh, -raw, 0.0)

    # 月度产量/需求
    if product == "SS":
        m = monthly[["date", "ss_out_300"]].dropna().copy()
        m["ss_out_yoy"] = m["ss_out_300"].pct_change(12)
        m = m.rename(columns={"ss_out_300": "ss_out_300_m"})
        m["out_asof_date"] = m["date"]
        tmp = pd.merge_asof(df[["date"]], m[["date", "ss_out_yoy", "out_asof_date"]], on="date", direction="backward")
        df["ss_out_yoy"] = tmp["ss_out_yoy"].values
        out_age = (df["date"] - tmp["out_asof_date"]).dt.days
        sup_score = np.where(out_age <= 50, -safe_tanh(df["ss_out_yoy"].fillna(0) / 0.08), 0.0)
    else:
        m = monthly[["date", "npi_cn_total_metal", "npi_import_metal"]].dropna(subset=["npi_cn_total_metal", "npi_import_metal"]).copy()
        m["ni_supply"] = m["npi_cn_total_metal"] + m["npi_import_metal"]
        m["ni_supply_yoy"] = m["ni_supply"].pct_change(12)
        m["out_asof_date"] = m["date"]
        tmp = pd.merge_asof(df[["date"]], m[["date", "ni_supply_yoy", "out_asof_date"]], on="date", direction="backward")
        df["ni_supply_yoy"] = tmp["ni_supply_yoy"].values
        out_age = (df["date"] - tmp["out_asof_date"]).dt.days
        sup_score = np.where(out_age <= 50, -safe_tanh(df["ni_supply_yoy"].fillna(0) / 0.15), 0.0)

    # 价格与趋势
    df["ma20"] = df["close"].rolling(20).mean()
    df["ma60"] = df["close"].rolling(60).mean()
    df["ret20"] = df["close"].pct_change(20)
    trend = 0.5 * safe_tanh((df["ma20"] / df["ma60"] - 1) / 0.015) + 0.5 * safe_tanh(df["ret20"] / 0.05)
    trend_score = pd.Series(trend, index=df.index)

    # 期限结构 carry
    tc = term_carry.reindex(df["date"]).values
    carry_score = pd.Series(safe_tanh((FULL_CARRY[product] - tc) / 0.06), index=df.index)

    # 基差 / 估值
    if product == "SS":
        df["basis"] = df["ss_spot_304"] - df["close"]
        df["basis_pct"] = df["basis"] / df["close"]
        z_basis = rolling_z(df["basis_pct"], 250, 120)
        value_score = 0.5 * safe_tanh(z_basis / 1.2) + 0.5 * safe_tanh(df["basis_pct"] / 0.04)
        df["basis_or_premium_pct"] = df["basis_pct"] * 100
        df["basis_or_premium"] = df["basis"]
    else:
        df["npi_equiv"] = df["npi_high"] * 100
        df["ni_premium"] = df["close"] - df["npi_equiv"]
        df["ni_premium_pct"] = df["ni_premium"] / df["npi_equiv"]
        z_prem = rolling_z(df["ni_premium_pct"], 250, 120)
        value_score = -(0.6 * safe_tanh(z_prem / 1.2) + 0.4 * safe_tanh((df["ni_premium_pct"] - 0.12) / 0.08))
        df["basis_or_premium_pct"] = df["ni_premium_pct"] * 100
        df["basis_or_premium"] = df["ni_premium"]

    # 基本面：库存(40%) + 成本利润(30%) + 供给(30%)
    if product == "SS":
        margin_pct = df["ss300_margin_fit"]
        margin_score = pd.Series(-safe_tanh(margin_pct / 0.06), index=df.index)
        fund = 0.4 * pd.Series(inv_score, index=df.index) + 0.3 * margin_score + 0.3 * pd.Series(sup_score, index=df.index)
    else:
        avg_cost = 0.5 * (df["npi_north_cost"] + df["npi_south_cost"])
        margin_pct = (df["npi_high"] - avg_cost) / df["npi_high"]
        margin_score = pd.Series(-safe_tanh(margin_pct / 0.08), index=df.index)
        fund = 0.4 * pd.Series(inv_score, index=df.index) + 0.3 * margin_score + 0.3 * pd.Series(sup_score, index=df.index)

    comps = {
        "趋势动量": (trend_score, 0.30),
        "期限结构": (carry_score, 0.15),
        "基差估值" if product == "SS" else "镍铁折价估值": (value_score, 0.30),
        "基本面驱动": (fund, 0.25),
    }
    score = sum(s.fillna(0) * w for s, w in comps.values())
    score = score.clip(-1, 1)
    # 预热期（前 120 个交易日）强制空仓
    score.iloc[:120] = 0.0

    pos = state_machine_signal(score, entry=0.25, exit_=0.05, flip=0.25)
    next_ret = df["close"].pct_change().shift(-1).fillna(0.0)
    turn = pos.diff().abs().fillna(abs(pos.iloc[0]))
    strat_ret = pos * next_ret - turn * 0.0003  # 单边往返约 3bp 滑点手续费
    bench_ret = df["close"].pct_change().fillna(0.0)
    mask = df["date"] >= pd.Timestamp("2020-07-01")
    strat_ret = strat_ret[mask]
    bench_ret = bench_ret[mask]
    pos_valid = pos[mask]
    dfv = df[mask].reset_index(drop=True)
    pos_valid = pos_valid.reset_index(drop=True)
    strat_ret = strat_ret.reset_index(drop=True)
    bench_ret = bench_ret.reset_index(drop=True)

    stats = perf_stats(strat_ret, exposure=pos_valid, trades=count_trades(pos_valid), benchmark_ret=bench_ret)
    latest = df.iloc[-1]
    latest_date = latest["date"]

    # 最新打分拆解
    def latest_component(name, s, w):
        v = float(s.iloc[-1]) if not pd.isna(s.iloc[-1]) else 0.0
        return {"name": name, "score": round(v * 100, 1), "weight": int(w * 100), "contribution": round(v * w * 100, 1)}

    comp_out = [latest_component(k, s, w) for k, (s, w) in comps.items()]
    raw = float(score.iloc[-1])
    if raw >= 0.25:
        direction, dir_code = "做多", "long"
    elif raw <= -0.25:
        direction, dir_code = "做空", "short"
    else:
        direction, dir_code = "观望", "flat"

    # 驱动说明
    drivers = []
    if product == "SS":
        basis_v = float(latest["basis"]) if not pd.isna(latest["basis"]) else 0
        drivers.append(f"304/2B无锡现货 {latest['ss_spot_304']:.0f} 元/吨，主力期货 {latest['close']:.0f}，基差 {basis_v:+.0f}（{latest['basis_pct']*100:+.1f}%）")
        if not pd.isna(latest["ss300_cost_fit"]):
            drivers.append(f"拟合300系成本 {latest['ss300_cost_fit']:.0f}，现货利润率 {latest['ss300_margin_fit']*100:+.1f}%")
        drivers.append(f"300系周度库存 {latest['ss_inv_300_w']/1e4:.1f} 万吨，近4周变化 {latest['ss_inv_chg4']/1e4:+.1f} 万吨（截至 {latest['ss_inv_300_date'].date() if not pd.isna(latest['ss_inv_300_date']) else '—'}）")
        drivers.append(f"高碳铬铁内蒙 {latest['fecr_price_north']:.0f} 元/吨，北方利润 {latest['fecr_north_margin']:+.0f} 元/吨；铬矿天津港 {latest['cr_ore_tianjin']:.1f} 元/吨度")
    else:
        drivers.append(f"高镍铁到厂价 {latest['npi_high']:.0f} 元/镍点 → 纯镍折算 {latest['npi_equiv']:.0f} 元/吨；沪镍主力 {latest['close']:.0f}，升水 {latest['ni_premium_pct']*100:+.1f}%")
        drivers.append(f"NPI北方成本 {latest['npi_north_cost']:.0f}，北方利润 {latest['npi_north_margin']:+.0f} 元/镍点；南方利润 {latest['npi_south_margin']:+.0f}")
        drivers.append(f"镍铁库存 {latest['npi_inv_total']:.2f} 万吨（中高镍 {latest['npi_inv_midhigh']:.2f} 万吨），3个月变化 {latest['npi_inv_chg3']:+.2f} 万吨，同比 {latest['npi_inv_yoy']*100:+.1f}%")

    def _fv(key, spec):
        v = latest.get(key, np.nan)
        try:
            if v is None or pd.isna(v):
                return "—"
            return spec.format(float(v))
        except Exception:
            return "—"

    if product == "SS":
        readings = [
            f"MA20 {latest['ma20']:.0f} / MA60 {latest['ma60']:.0f}，20日涨跌 {latest['ret20']*100:+.1f}%",
            f"年化升水 {tc[-1]*100:+.2f}% vs 持有成本 {FULL_CARRY['SS']*100:.1f}%",
            f"现货-期货基差 {latest['basis']:+.0f} 元/吨（{latest['basis_pct']*100:+.1f}%）",
            f"300系库存4周变化 {latest['ss_inv_chg4']/1e4:+.1f} 万吨；现货利润率 {latest['ss300_margin_fit']*100:+.1f}%；产量同比 {_fv('ss_out_yoy', '{:+.1%}')}",
        ]
    else:
        readings = [
            f"MA20 {latest['ma20']:.0f} / MA60 {latest['ma60']:.0f}，20日涨跌 {latest['ret20']*100:+.1f}%",
            f"年化升水 {tc[-1]*100:+.2f}% vs 持有成本 {FULL_CARRY['NI']*100:.1f}%",
            f"沪镍较NPI折算升水 {latest['ni_premium_pct']*100:+.1f}%（升水历史分位 {float((df['ni_premium_pct'] <= latest['ni_premium_pct']).mean())*100:.1f}%）",
            f"镍铁库存同比 {latest['npi_inv_yoy']*100:+.1f}%、3月 {latest['npi_inv_chg3']:+.2f} 万吨；平均成本利润 {((latest['npi_high'] - 0.5*(latest['npi_north_cost']+latest['npi_south_cost']))/latest['npi_high'])*100:+.1f}%；供应同比 {_fv('ni_supply_yoy', '{:+.1%}')}",
        ]
    factor_table = []
    for i, (k, (s, w)) in enumerate(comps.items()):
        sc = comp_out[i]["score"]
        tone = "bull" if sc >= 20 else ("bear" if sc <= -20 else "neutral")
        factor_table.append({"factor": k, "score": sc, "tone": tone, "reading": readings[i], "weight": int(w * 100)})

    # 图表数据（2020-07 起）
    outright = {
        "dates": [fmt_date(x) for x in dfv["date"]],
        "close": arr(dfv["close"].values, 1),
        "ma20": arr(dfv["ma20"].values, 1),
        "ma60": arr(dfv["ma60"].values, 1),
        "equity": arr((1 + strat_ret).cumprod().values, 4),
        "benchmark": arr((1 + bench_ret).cumprod().values, 4),
        "position": arr(pos_valid.values, 0),
        "score": arr(score[mask].values, 3),
        "stats": stats,
        "signal": {"direction": direction, "code": dir_code, "score": round(raw * 100, 1),
                   "components": comp_out, "drivers": drivers, "factor_table": factor_table},
        "metrics": {
            "close": round(float(latest["close"]), 0),
            "spot": round(float(latest["ss_spot_304"]), 0) if product == "SS" else round(float(latest["npi_equiv"]), 0),
            "basis_or_premium_pct": round(float(latest["basis_or_premium_pct"]), 2),
            "basis_or_premium": round(float(latest["basis_or_premium"]), 0),
            "carry_annual": round(float(tc[-1]) * 100, 2) if not np.isnan(tc[-1]) else None,
            "erp": None,
        },
    }
    return outright, df, score, pos


# ----------------------------------------------------------------------------
# 跨品种策略
# ----------------------------------------------------------------------------
def _rolling_ols_hedge(y: pd.Series, x: pd.Series, window=120, min_periods=60):
    """滚动双变量 OLS：y = alpha + beta*x，返回 beta、alpha、残差。"""
    cov = y.rolling(window, min_periods=min_periods).cov(x)
    var = x.rolling(window, min_periods=min_periods).var()
    beta = cov / var.replace(0, np.nan)
    alpha = y.rolling(window, min_periods=min_periods).mean() - beta * x.rolling(window, min_periods=min_periods).mean()
    resid = y - alpha - beta * x
    # 结构性 beta 变负等异常做截断保护
    beta = beta.clip(lower=0.0)
    return alpha, beta, resid


def _rolling_ols3(y_arr, X_arr, window=250, min_periods=150):
    """滚动三元线性回归，返回系数与残差序列（numpy 循环实现，样本约 1500 行）。"""
    n = len(y_arr)
    coef = np.full((n, 3), np.nan)
    for i in range(min_periods, n + 1):
        sl = slice(i - window if i > window else 0, i)
        Xw = X_arr[sl]
        yw = y_arr[sl]
        if np.isnan(Xw).any() or np.isnan(yw).any():
            continue
        X1 = np.column_stack([np.ones(len(Xw)), Xw[:, 0], Xw[:, 1]])
        try:
            b, *_ = np.linalg.lstsq(X1, yw, rcond=None)
            coef[i - 1] = b
        except np.linalg.LinAlgError:
            pass
    resid = np.full(n, np.nan)
    for i in range(min_periods, n):
        b = coef[i]
        if np.isnan(b).any():
            continue
        resid[i] = y_arr[i] - (b[0] + b[1] * X_arr[i, 0] + b[2] * X_arr[i, 1])
    return coef, resid


def build_cross(ss_close: pd.Series, ni_close: pd.Series, daily: pd.DataFrame):
    # 合并价格与基本面
    px = pd.DataFrame({"ss": ss_close, "ni": ni_close}).dropna()
    fcols = ["date", "npi_high", "npi_north_cost", "npi_south_cost", "fecr_price_north",
             "cr_ore_tianjin", "ss_spot_304", "ss300_cost_fit"]
    f = daily[fcols].copy()
    base = px.reset_index().rename(columns={"index": "date"})
    base = pd.merge_asof(base.sort_values("date"), f.sort_values("date"), on="date", direction="backward")
    base = base[base["date"] >= "2020-01-01"].reset_index(drop=True)
    base["log_ss"] = np.log(base["ss"])
    base["log_ni"] = np.log(base["ni"])

    # ---- 策略 A：SS-NI 成本价差法 ----
    # 成本价差（元/镍点）= 纯镍价格 - 不锈钢隐含镍成本
    #   纯镍价格 = NI / 100（元/镍点）
    #   铬成本 = 高碳铬铁价 / 50 × 18 = 0.36 × FeCr（元/吨SS）
    #   不锈钢隐含镍成本 = (SS - 铬成本 - 2600) / 8（元/镍点）
    # 等价于合理 SS 价 = 0.08×NI + 0.36×FeCr + 2600；每吨 SS 含镍 8%，对冲 0.08 吨 NI
    # （10 手 SS = 50 吨 → 4 手 NI，名义对冲比 = 0.08×NI/SS，随镍价动态变化而非等价值）。
    base["cr_cost"] = 0.36 * base["fecr_price_north"]
    base["ni_cost_implied"] = (base["ss"] - base["cr_cost"] - 2600.0) / 8.0
    base["pure_ni"] = base["ni"] / 100.0
    base["spread"] = base["pure_ni"] - base["ni_cost_implied"]
    base["spread_rate"] = base["spread"] / base["pure_ni"]
    base["fair_ss_cost"] = base["ss"] + 8.0 * base["spread"]
    base["premium_cost"] = (base["ss"] - base["fair_ss_cost"]) / base["fair_ss_cost"]
    dfs = base.dropna(subset=["fecr_price_north", "spread"]).reset_index(drop=True)
    dfs["z_spread"] = rolling_z(dfs["spread_rate"], 250, 120)
    dfs["z_premium"] = rolling_z(dfs["premium_cost"], 250, 120)

    ENTRY_Z, EXIT_Z = 1.6, 0.3
    pos = np.zeros(len(dfs))
    cur = 0
    for i, zi in enumerate(dfs["z_spread"].values):
        if np.isnan(zi):
            cur = 0
        elif cur == 0:
            # 成本价差率高（SS 相对纯镍便宜）→ 多 SS / 空 NI；低 → 空 SS / 多 NI
            if zi >= ENTRY_Z:
                cur = 1
            elif zi <= -ENTRY_Z:
                cur = -1
        elif cur == 1:
            if zi <= EXIT_Z:
                cur = 0
        elif cur == -1:
            if zi >= -EXIT_Z:
                cur = 0
        pos[i] = cur
    dfs["pos_ratio"] = pos
    r_ss = dfs["ss"].pct_change()
    r_ni = dfs["ni"].pct_change()
    # 固定 0.08 吨 Ni / 吨 SS；t-1 日名义占比 w = 0.08×NI/SS，组合收益按总名义（1+w）归一
    w_notional = (0.08 * dfs["ni"] / dfs["ss"]).shift(1)
    gross_ret = (r_ss - w_notional * r_ni) / (1.0 + w_notional)
    turn = dfs["pos_ratio"].diff().abs().fillna(abs(dfs["pos_ratio"].iloc[0]))
    ret_ratio = (dfs["pos_ratio"].shift(1) * gross_ret - turn * 0.0003).fillna(0.0)
    mask = dfs["date"] >= pd.Timestamp("2021-07-01")
    ret_ratio_v = ret_ratio[mask].reset_index(drop=True)
    base_v = dfs[mask].reset_index(drop=True)
    stats_ratio = perf_stats(ret_ratio_v, exposure=base_v["pos_ratio"], trades=count_trades(base_v["pos_ratio"]))

    last = dfs.iloc[-1]
    zr = float(last["z_spread"]) if not pd.isna(last["z_spread"]) else 0.0
    last_pos = int(last["pos_ratio"])
    if last_pos == 1:
        sig_r, code_r = "多SS / 空NI（成本价差率偏高）", "long_ss"
    elif last_pos == -1:
        sig_r, code_r = "空SS / 多NI（成本价差率偏低）", "short_ss"
    else:
        sig_r, code_r = "观望", "flat"
    # 每吨 SS 含镍 8%：10 手 SS（50 吨）对应 4.0 手 NI（1 吨/手）
    ss_lots = 10
    ni_lots_exact = 0.08 * ss_lots * 5.0
    ni_lots = round(ni_lots_exact, 1)
    ss_notional = ss_lots * 5 * float(last["ss"])
    ni_notional = ni_lots_exact * float(last["ni"])
    ratio_strategy = {
        "dates": [fmt_date(x) for x in base_v["date"]],
        "spread": arr(base_v["spread"].values, 1),
        "spread_rate": arr((base_v["spread_rate"] * 100).values, 2),
        "fair_ss": arr(base_v["fair_ss_cost"].values, 0),
        "z": arr(base_v["z_spread"].values, 2),
        "z_premium": arr(base_v["z_premium"].values, 2),
        "equity": arr((1 + ret_ratio_v).cumprod().values, 4),
        "position": arr(base_v["pos_ratio"].values, 0),
        "stats": stats_ratio,
        "current": {
            "date": fmt_date(last["date"]),
            "ss": round(float(last["ss"]), 0),
            "ni": round(float(last["ni"]), 0),
            "fecr": round(float(last["fecr_price_north"]), 0),
            "cr_cost": round(float(last["cr_cost"]), 0),
            "ni_cost_implied": round(float(last["ni_cost_implied"]), 0),
            "pure_ni": round(float(last["pure_ni"]), 1),
            "spread": round(float(last["spread"]), 1),
            "spread_rate_pct": round(float(last["spread_rate"]) * 100, 2),
            "spread_pctile": round(float((dfs["spread_rate"] <= last["spread_rate"]).mean()) * 100, 1),
            "fair_ss": round(float(last["fair_ss_cost"]), 0),
            "premium": round(float(last["ss"] - last["fair_ss_cost"]), 0),
            "premium_pct": round(float(last["premium_cost"]) * 100, 2),
            "z": round(zr, 2),
            "position": last_pos,
            "signal": sig_r, "signal_code": code_r,
            "hedge_lots": f"{ss_lots} 手 SS : {ni_lots} 手 NI（每吨 SS 含镍 8% → 0.08 吨 Ni）",
            "hedge_notional": f"SS {ss_notional/1e4:.1f} 万 vs NI {ni_notional/1e4:.1f} 万",
            "hedge_ratio_pct": round(ni_notional / ss_notional * 100, 1),
            "params": {"window": 250, "entry_z": ENTRY_Z, "exit_z": EXIT_Z},
            "note": f"成本价差 = 纯镍价格(NI/100) − 不锈钢隐含镍成本[(SS−0.36×FeCr−2600)/8]；成本价差率 = 成本价差/纯镍价格，250日滚动 z，±{ENTRY_Z:.1f}σ 入场、±{EXIT_Z:.1f}σ 离场；1 吨 SS 对冲 0.08 吨 NI（10手SS:4手NI），非等价值",
        },
    }

    # ---- 策略 B：成本公式拆解与 SS 合理价锚 ----
    # 与策略 A 同一成本价差口径：SS 合理价 = 0.08×NI + 0.36×FeCr + 2600
    cost_anchor = {
        "dates": [fmt_date(x) for x in base_v["date"]],
        "ss": arr(base_v["ss"].values, 0),
        "fair": arr(base_v["fair_ss_cost"].values, 0),
        "premium_pct": arr((base_v["premium_cost"] * 100).values, 2),
        "z": arr(base_v["z_premium"].values, 2),
        "current": {
            "fair_ss": round(float(last["fair_ss_cost"]), 0),
            "ss": round(float(last["ss"]), 0),
            "premium": round(float(last["ss"] - last["fair_ss_cost"]), 0),
            "premium_pct": round(float(last["premium_cost"]) * 100, 2),
            "z": round(float(last["z_premium"]), 2) if not pd.isna(last["z_premium"]) else 0.0,
            "premium_pctile": round(float((dfs["premium_cost"] <= last["premium_cost"]).mean()) * 100, 1),
            "cr_cost": round(float(last["cr_cost"]), 0),
            "ni_cost_total": round(float(8.0 * last["pure_ni"]), 0),
            "other_cost": 2600,
            "ni_cost_share_pct": round(float(8.0 * last["pure_ni"] / last["fair_ss_cost"]) * 100, 1),
            "cr_cost_share_pct": round(float(last["cr_cost"] / last["fair_ss_cost"]) * 100, 1),
            "other_cost_share_pct": round(float(2600.0 / last["fair_ss_cost"]) * 100, 1),
            "hedge_lots": f"10 手 SS : 4.0 手 NI（0.08 吨 Ni/吨 SS）",
            "note": f"SS 合理价 = 8%×纯镍价 + 0.36×高碳铬铁 + 2600 元/吨其他成本；当前纯镍 {last['pure_ni']:.1f} 元/镍点 vs SS 隐含镍成本 {last['ni_cost_implied']:.1f} 元/镍点。作为策略①的估值锚，不单独纳入组合",
        },
    }

    # ---- 策略 C：NPI-NI 折算价差 ----
    dfn = base.dropna(subset=["npi_high", "npi_north_cost", "npi_south_cost"]).reset_index(drop=True)
    dfn["npi_equiv"] = dfn["npi_high"] * 100
    dfn["premium"] = dfn["ni"] - dfn["npi_equiv"]
    dfn["premium_pct"] = dfn["premium"] / dfn["npi_equiv"]
    dfn["z"] = rolling_z(dfn["premium_pct"], 250, 120)
    # 该价差受印尼NPI产能扩张影响存在结构性下移，仅作为产业链估值监控，不做独立回测
    mask_n = dfn["date"] >= pd.Timestamp("2022-01-01")
    dfn_v = dfn[mask_n].reset_index(drop=True)
    lastn = dfn.iloc[-1]
    zn = float(lastn["z"]) if not pd.isna(lastn["z"]) else 0.0
    if zn >= 1.5:
        sig_n, code_n = "沪镍相对镍铁偏贵（成本支撑弱）", "short"
    elif zn <= -1.5:
        sig_n, code_n = "沪镍相对镍铁低估（成本支撑强）", "long"
    else:
        sig_n, code_n = "折算价差中性", "flat"
    npi_ni = {
        "dates": [fmt_date(x) for x in dfn_v["date"]],
        "ni": arr(dfn_v["ni"].values, 0),
        "npi_equiv": arr(dfn_v["npi_equiv"].values, 0),
        "premium_pct": arr((dfn_v["premium_pct"] * 100).values, 2),
        "z": arr(dfn_v["z"].values, 2),
        "current": {
            "ni": round(float(lastn["ni"]), 0),
            "npi_equiv": round(float(lastn["npi_equiv"]), 0),
            "premium": round(float(lastn["premium"]), 0),
            "premium_pct": round(float(lastn["premium_pct"]) * 100, 2),
            "z": round(zn, 2),
            "signal": sig_n, "signal_code": code_n,
            "hist_mean_pct": round(float(dfn["premium_pct"].mean()) * 100, 2),
            "hist_pctile": round(float((dfn["premium_pct"] <= lastn["premium_pct"]).mean()) * 100, 1),
            "note": "NPI纯镍折算价 = 高镍铁到厂价(元/镍点)×100；价差 = 沪镍 - NPI折算价",
        },
    }

    return {"ratio": ratio_strategy, "cost_anchor": cost_anchor, "npi_ni": npi_ni}


# ----------------------------------------------------------------------------
# 组合与输出
# ----------------------------------------------------------------------------
def _align_returns(series_dict):
    df = pd.DataFrame(series_dict).sort_index()
    return df.fillna(0.0)


def build_rawmix(cont, daily, monthly):
    """镍系原料性价比与不锈钢用料结构模块。"""
    raw_path = DATA_DIR / "fundamentals_rawmix.csv"
    rm = db.read_table_or_csv("fundamentals_rawmix", raw_path, parse_dates=["date"]).sort_values("date")
    # 日度：NPI / FENI / 纯镍折算价与替代价差
    ni = cont[cont["product"] == "NI"][["date", "close"]].rename(columns={"close": "ni_close"}).sort_values("date")
    # 以沪镍交易日为骨架，NPI/FENI 等现货缺失日按前值填充，保证纯镍价格与期货同步更新
    px = pd.merge_asof(ni[ni["date"] >= "2024-01-01"], daily.sort_values("date"), on="date", direction="backward")
    px = pd.merge_asof(px, rm[["date", "npi_cn_low_ni_pct"]].sort_values("date"), on="date", direction="backward")
    px["pure_ni"] = px["ni_close"] / 100.0
    px["npi_discount"] = px["npi_high"] - px["pure_ni"]
    px["npi_discount_pct"] = px["npi_discount"] / px["pure_ni"] * 100.0
    px["npi_feni_spread"] = px["npi_high"] - px["feni_price"]
    px["low_npi_ni_point"] = px["npi_low"] / px["npi_cn_low_ni_pct"]
    px = px[px["date"] >= pd.Timestamp("2024-01-01")].copy()
    px = px.dropna(subset=["npi_high", "pure_ni"]).reset_index(drop=True)

    # 月度：分系产量、废钢占比、NPI 产量与库存、镍需求当量
    mon = monthly[["date", "ss_out_200", "ss_out_300", "ss_out_400", "ss_out_total",
                   "npi_inv_total", "npi_inv_midhigh", "npi_id_phys", "npi_import_phys"]].copy()
    mon = pd.merge_asof(mon.sort_values("date"), rm, on="date", direction="backward")
    mon["out_200"] = mon["ss_out_200"] / 1e4
    mon["out_300"] = mon["ss_out_300"] / 1e4
    mon["out_400"] = mon["ss_out_400"] / 1e4
    mon["out_total"] = mon["ss_out_total"] / 1e4
    mon = mon.dropna(subset=["out_300"]).sort_values("date").reset_index(drop=True)
    mon["share_300"] = mon["out_300"] / mon["out_total"] * 100.0
    # 镍需求当量估算：300系 8%Ni、200系 1.5%Ni；按废钢使用占比扣减原生镍
    mon["ni_demand_gross"] = mon["out_300"] * 0.08 + mon["out_200"] * 0.015
    mon["ni_demand_primary"] = (mon["out_300"] * 0.08 * (1 - mon["scrap_ratio_300"] / 100.0)
                                + mon["out_200"] * 0.015 * (1 - mon["scrap_ratio_200"] / 100.0))
    mon["ni_scrap_saving"] = mon["ni_demand_gross"] - mon["ni_demand_primary"]
    mon = mon.tail(36).reset_index(drop=True)

    last = px.iloc[-1]
    ml = mon.iloc[-1]
    prev = mon.iloc[-2] if len(mon) > 1 else ml
    # 同比：12 个月前（若存在）
    yoy_row = mon[mon["date"] <= ml["date"] - pd.DateOffset(years=1)].tail(1)
    yoy = yoy_row.iloc[0] if len(yoy_row) else None
    out_yoy = ((ml["out_300"] / yoy["out_300"] - 1) * 100.0) if yoy is not None and yoy["out_300"] else None
    scrap_chg = ml["scrap_ratio_300"] - prev["scrap_ratio_300"]
    discount = float(last["npi_discount"])
    discount_pct = float(last["npi_discount_pct"])
    npi_high = float(last["npi_high"])
    pure_ni = float(last["pure_ni"])
    feni = float(last["feni_price"]) if pd.notna(last["feni_price"]) else None
    indo = float(last["npi_indo_fwd"]) if pd.notna(last["npi_indo_fwd"]) else None
    low_pt = float(last["low_npi_ni_point"]) if pd.notna(last["low_npi_ni_point"]) else None

    conclusion = (
        f"高镍铁 {npi_high:,.0f} 元/镍点，较纯镍折算价 {pure_ni:,.1f} 元/镍点"
        f"{'低' if discount < 0 else '高'} {abs(discount):,.1f} 元/镍点（{discount_pct:,.1f}%），高镍铁经济性占优；"
        f"水淬镍 FENI {feni:,.0f} 元/镍点，较 NPI {'高' if feni >= npi_high else '低'} {abs(feni - npi_high):,.0f} 元/镍点；"
        f"印尼 NPI 远期 {indo:,.1f} 元/镍点，较国内{'高' if indo >= npi_high else '低'} {abs(indo - npi_high):,.1f} 元/镍点，进口套利空间有限。"
        f"11 月 300 系废不锈钢使用占比 {ml['scrap_ratio_300']:.1f}%（较上月 {scrap_chg:+.1f} 个百分点），"
        f"200 系 {ml['scrap_ratio_200']:.1f}%、400 系 {ml['scrap_ratio_400']:.1f}%；废钢经济性持续挤压原生镍需求。"
        f"11 月 300 系产量 {ml['out_300']:.1f} 万吨、占比 {ml['share_300']:.1f}%（同比 {out_yoy:+.1f}%），"
        f"300+200 系镍需求当量 {ml['ni_demand_gross']:.1f} 万吨，扣减废钢后原生镍需求约 {ml['ni_demand_primary']:.1f} 万吨。"
        f"NPI 北方利润 {float(last['npi_north_margin']):+.1f} 元/镍点、南方 {float(last['npi_south_margin']):+.1f} 元/镍点，"
        f"北方有利润、南方亏损，供应有韧性但边际减产压力增加。当前配方偏向：高镍铁 + 废钢占优，纯镍主要用于调镍与品质补充。"
    )

    return {
        "price_asof": fmt_date(last["date"]),
        "month_asof": fmt_date(ml["date"]),
        "current": {
            "npi_high": round(npi_high, 1),
            "pure_ni": round(pure_ni, 1),
            "feni": round(feni, 1) if feni is not None else None,
            "indo_fwd": round(indo, 1) if indo is not None else None,
            "npi_discount": round(discount, 1),
            "npi_discount_pct": round(discount_pct, 2),
            "npi_feni_spread": round(npi_high - feni, 1) if feni is not None else None,
            "low_npi_price": round(float(last["npi_low"]), 0) if pd.notna(last["npi_low"]) else None,
            "low_ni_pct": round(float(last["npi_cn_low_ni_pct"]), 2),
            "low_npi_ni_point": round(low_pt, 1) if low_pt is not None else None,
            "npi_north_cost": round(float(last["npi_north_cost"]), 1),
            "npi_north_margin": round(float(last["npi_north_margin"]), 1),
            "npi_south_cost": round(float(last["npi_south_cost"]), 1),
            "npi_south_margin": round(float(last["npi_south_margin"]), 1),
            "scrap_ratio_300": round(float(ml["scrap_ratio_300"]), 1),
            "scrap_ratio_200": round(float(ml["scrap_ratio_200"]), 1),
            "scrap_ratio_400": round(float(ml["scrap_ratio_400"]), 1),
            "scrap_ratio_300_chg": round(float(scrap_chg), 1),
            "out_300": round(float(ml["out_300"]), 1),
            "out_300_yoy": round(float(out_yoy), 1) if out_yoy is not None else None,
            "share_300": round(float(ml["share_300"]), 1),
            "out_total": round(float(ml["out_total"]), 1),
            "npi_inv": round(float(ml["npi_inv_total"]), 2),
            "npi_high_phys": round(float(ml["npi_cn_high_phys"]), 2),
            "npi_low_phys": round(float(ml["npi_cn_low_phys"]), 2),
            "npi_cn_metal": round(float(ml["npi_cn_high_metal"] + ml["npi_cn_low_metal"]), 2),
            "ni_demand_gross": round(float(ml["ni_demand_gross"]), 2),
            "ni_demand_primary": round(float(ml["ni_demand_primary"]), 2),
            "ni_scrap_saving": round(float(ml["ni_scrap_saving"]), 2),
        },
        "daily": {
            "dates": [fmt_date(x) for x in px["date"]],
            "npi_high": arr(px["npi_high"].values, 1),
            "pure_ni": arr(px["pure_ni"].values, 1),
            "feni": arr(px["feni_price"].values, 1),
            "npi_indo": arr(px["npi_indo_fwd"].values, 1),
            "npi_discount": arr(px["npi_discount"].values, 1),
            "npi_discount_pct": arr(px["npi_discount_pct"].values, 2),
            "npi_feni_spread": arr(px["npi_feni_spread"].values, 1),
        },
        "monthly": {
            "dates": [fmt_date(x) for x in mon["date"]],
            "out_200": arr(mon["out_200"].values, 1),
            "out_300": arr(mon["out_300"].values, 1),
            "out_400": arr(mon["out_400"].values, 1),
            "out_total": arr(mon["out_total"].values, 1),
            "share_300": arr(mon["share_300"].values, 1),
            "scrap_ratio_300": arr(mon["scrap_ratio_300"].values, 1),
            "scrap_ratio_200": arr(mon["scrap_ratio_200"].values, 1),
            "scrap_ratio_400": arr(mon["scrap_ratio_400"].values, 1),
            "npi_inv": arr(mon["npi_inv_total"].values, 2),
            "npi_high_phys": arr(mon["npi_cn_high_phys"].values, 2),
            "npi_low_phys": arr(mon["npi_cn_low_phys"].values, 2),
            "ni_demand_gross": arr(mon["ni_demand_gross"].values, 2),
            "ni_demand_primary": arr(mon["ni_demand_primary"].values, 2),
            "ni_scrap_saving": arr(mon["ni_scrap_saving"].values, 2),
        },
        "conclusion": conclusion,
        "note": "口径：高镍铁/印尼 NPI/FENI 为元/镍点；纯镍按沪镍主力收盘价÷100折算；低镍铁折镍点=低镍铁价÷平均镍含量（%，仅作参考，实际多用作铁源）；废不锈钢使用占比来自 Mysteel 32 家样本；NPI 产量为国产高/低镍铁实物量；镍需求当量为估算（300系 8%Ni、200系 1.5%Ni，并按废钢使用占比扣减原生镍需求），仅用于观察配方与需求弹性变化，不等同于精炼镍实际消费。",
    }


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    daily, weekly, monthly, cont, contracts, rt, snap, cost_model = load_inputs()

    # 期限结构与跨月（主力-次主力价差 + 无风险窗口 + 基本面近远月强弱）
    cal_ss = build_calendar_v2("SS", contracts, cont[cont["product"] == "SS"], daily, weekly, monthly)
    cal_ni = build_calendar_v2("NI", contracts, cont[cont["product"] == "NI"], daily, weekly, monthly)

    # 单边
    ss_out, ss_df, ss_score, ss_pos = build_outright(
        "SS", cont, daily, weekly, monthly, cal_ss["term_carry"], cost_model)
    ni_out, ni_df, ni_score, ni_pos = build_outright(
        "NI", cont, daily, weekly, monthly, cal_ni["term_carry"], cost_model)

    # 跨品种
    ss_close = cont[cont["product"] == "SS"].set_index("date")["close"]
    ni_close = cont[cont["product"] == "NI"].set_index("date")["close"]
    cross = build_cross(ss_close, ni_close, daily)
    rawmix = build_rawmix(cont, daily, monthly)

    # 实时行情 / 期限结构
    def build_rt(product):
        r = rt[rt["product"] == product].copy()
        r["month"] = r["symbol"].str[2:].astype(int)
        r = r.sort_values("month")
        r["is_main"] = r["position"] == r["position"].max()
        main = r[r["is_main"]].iloc[0]
        prev = main["presettlement"]
        chg = main["trade"] - prev
        curve = [{"contract": row["symbol"], "price": round(float(row["trade"]), 0),
                  "oi": int(row["position"]), "volume": int(row["volume"]),
                  "is_main": bool(row["is_main"])} for _, row in r[r["trade"] > 0].iterrows()]
        return {
            "main_contract": main["symbol"],
            "price": round(float(main["trade"]), 0),
            "prev_settle": round(float(prev), 0),
            "change": round(float(chg), 0),
            "change_pct": round(float(chg / prev) * 100, 2) if prev else None,
            "high": round(float(main["high"]), 0),
            "low": round(float(main["low"]), 0),
            "volume": int(main["volume"]),
            "open_interest": int(main["position"]),
            "ticktime": f"{main['tradedate']} {main['ticktime']}",
            "curve": curve,
        }

    rt_data = {p: build_rt(p) for p in ["SS", "NI"]}

    # 最新数据快照与看板所需基本面序列
    def tail_series(df, cols, start="2023-01-01"):
        sub = df[df["date"] >= pd.Timestamp(start)]
        out = {"dates": [fmt_date(x) for x in sub["date"]]}
        for c in cols:
            out[c] = arr(sub[c].values, 3)
        return out

    fund_daily = tail_series(daily, ["ss_spot_304", "npi_high", "fecr_price_north", "fecr_cost_north",
                                     "cr_ore_tianjin", "npi_north_cost", "npi_south_cost", "ss300_cost_fit",
                                     "ss300_margin_fit"], "2023-01-01")
    fund_daily["npi_equiv"] = arr((daily[daily["date"] >= "2023-01-01"]["npi_high"] * 100).values, 0)
    fund_weekly = tail_series(weekly, ["ss_inv_300", "ss_inv_total", "chrome_port_inv"], "2022-01-01")
    fund_monthly = tail_series(monthly, ["ss_out_300", "ss_out_total", "fecr_out_high", "fecr_out_total",
                                         "npi_inv_total", "npi_inv_midhigh", "npi_cn_total_metal",
                                         "npi_id_metal", "npi_import_metal", "cr_ore_import", "fecr_net_import",
                                         "ss_demand_apparent"], "2022-01-01")

    # 组合净值（等波动加权近似为等权，展示分散效果）
    def aligned_ret(bt):
        d = bt.get("backtest", bt)
        eq = pd.Series(d["equity"], index=pd.to_datetime(d["dates"]))
        return eq.pct_change().fillna(eq.iloc[0] - 1)

    # 跨月价差均值回归、成本公式估值锚不纳入组合；组合保留三类经回测验证的策略
    sleeves = {
        "不锈钢单边": aligned_ret(ss_out),
        "沪镍单边": aligned_ret(ni_out),
        "SS-NI成本价差": pd.Series(cross["ratio"]["equity"], index=pd.to_datetime(cross["ratio"]["dates"])).pct_change().fillna(0),
    }
    port = _align_returns(sleeves)
    port["portfolio"] = port.mean(axis=1)
    port_eq = (1 + port["portfolio"]).cumprod()
    port_stats = perf_stats(port["portfolio"])

    # 实时价格补充到市场卡片
    market = {}
    for p, out, dfp in [("SS", ss_out, ss_df), ("NI", ni_out, ni_df)]:
        last = dfp.iloc[-1]
        rt_p = rt_data[p]
        market[p] = {
            "name": "不锈钢" if p == "SS" else "沪镍",
            "realtime": rt_p,
            "daily_date": fmt_date(last["date"]),
            "daily_close": round(float(last["close"]), 0),
            "metrics": out["metrics"],
            "fundamentals": {
                "spot_304": snap["daily"]["ss_spot_304"],
                "npi_high": snap["daily"]["npi_high"],
                "fecr_price_north": snap["daily"]["fecr_price_north"],
                "fecr_north_margin": snap["daily"]["fecr_north_margin"],
                "npi_north_margin": snap["daily"]["npi_north_margin"],
                "ss300_cost_model": snap["daily"]["ss300_cost_model"],
                "ss300_margin_calc": snap["daily"]["ss300_margin_calc"],
                "ss_inv_300": snap["weekly"]["ss_inv_300"],
                "chrome_port_inv": snap["weekly"]["chrome_port_inv"],
                "npi_inv_total": snap["monthly"]["npi_inv_total"],
                "ss_out_300": snap["monthly"]["ss_out_300"],
            },
        }

    result = {
        "meta": {
            "futures_date": str(cont["date"].max().date()),
            "spot_date": snap["daily"]["ss_spot_304"]["date"],
            "realtime_time": rt_data["SS"]["ticktime"],
            "cost_model": cost_model,
        },
        "market": market,
        "outright": {"SS": ss_out, "NI": ni_out},
        "calendar": {
            "SS": {k: cal_ss[k] for k in ["main_next", "pairs", "history", "backtest", "fundamental", "fundamental_series", "full_carry", "arb_cost"]},
            "NI": {k: cal_ni[k] for k in ["main_next", "pairs", "history", "backtest", "fundamental", "fundamental_series", "full_carry", "arb_cost"]},
        },
        "cross": cross,
        "rawmix": rawmix,
        "portfolio": {
            "dates": [fmt_date(x) for x in port_eq.index],
            "equity": arr(port_eq.values, 4),
            "stats": port_stats,
            "sleeves": {k: arr((1 + port[k]).cumprod().values, 4) for k in ["portfolio"] + list(sleeves.keys())},
        },
        "fundamentals": {
            "daily": fund_daily,
            "weekly": fund_weekly,
            "monthly": fund_monthly,
            "snapshot": snap,
            "cost_model": cost_model,
        },
    }

    out_path = OUT_DIR / "strategy_data.json"

    def sanitize(obj):
        if isinstance(obj, dict):
            return {k: sanitize(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [sanitize(v) for v in obj]
        if isinstance(obj, (float, np.floating)):
            v = float(obj)
            return None if (math.isnan(v) or math.isinf(v)) else v
        if isinstance(obj, (np.integer,)):
            return int(obj)
        return obj

    result = sanitize(result)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    print(f"已输出 {out_path} ({out_path.stat().st_size/1e6:.2f} MB)")
    if db.enabled():
        db.write_document("strategy_data", result)
        print("[db] 已同步 strategy_data 到 PostgreSQL")

    # 控制台摘要
    for p in ["SS", "NI"]:
        s = result["outright"][p]["signal"]
        st = result["outright"][p]["stats"]
        print(f"\n[{p}] 单边: {s['direction']} 分数={s['score']} | 年化={st['ann_ret']}% 夏普={st['sharpe']} 回撤={st['max_dd']}% 交易={st['trades']}")
        print("   ", [(c["name"], c["score"]) for c in s["components"]])
        mn = result["calendar"][p]["main_next"]
        print(f"  主力-次主力 {mn['near']}-{mn['far']}: spread={mn['spread']} z={mn['z']} {mn['signal']} carry={mn['carry_annual']}% vs 成本{mn['full_carry']}% 距无风险窗口={mn['arb_gap_points']}元/吨 基本面={mn['fundamental_score']}")
        print(f"    近远月强弱: {result['calendar'][p]['fundamental']['label']} ({result['calendar'][p]['fundamental']['score']})")
        rb = result["calendar"][p]["backtest"]["stats"]
        rbb = result["calendar"][p]["backtest"]["base_stats"]
        print(f"  主力-次主力回测(基本面过滤+无风险): 年化={rb['ann_ret']}% 夏普={rb['sharpe']} 回撤={rb['max_dd']}% 交易={rb['trades']} | 纯z基准: 年化={rbb['ann_ret']}% 夏普={rbb['sharpe']}")
    for k in ["ratio", "cost_anchor", "npi_ni"]:
        c = result["cross"][k]
        print(f"\n[{k}] {c['current']}")
        if "stats" in c:
            print(f"   stats={c['stats']}")
    print("\n组合:", result["portfolio"]["stats"])


if __name__ == "__main__":
    main()
