"""跨月套利引擎（v2）。

聚焦三件事：
  1. 无风险期现/跨期套利窗口：远月升水是否覆盖资金+仓储+交割成本
  2. 主力—次主力价差：按持仓量识别主力/次主力，滚动 z-score 均值回归
  3. 基本面近远月强弱：基差、库存、成本利润、供给增速合成近远月强弱分，
     对正套/反套信号做共振过滤
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

TRADING_DAYS = 252
FULL_CARRY = {"SS": 0.07, "NI": 0.06}
ARB_COST = {"SS": 25.0, "NI": 80.0}       # 交割+手续费+滑点等一次性成本（元/吨）
COST_SPREAD = {"SS": 10.0, "NI": 50.0}    # 价差策略双边成本（元/吨）
MARGIN_RATE = 0.10
CONTRACT_MULT = {"SS": 5, "NI": 1}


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
        out.append(None if (np.isnan(v) or np.isinf(v)) else round(float(v), nd))
    return out


def perf_stats(daily_ret: pd.Series, trades: int | None = None, exposure: pd.Series | None = None) -> dict:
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
    return stats


def count_trades(pos: pd.Series) -> int:
    if len(pos) == 0:
        return 0
    return int((pos.diff().fillna(pos.iloc[0]) != 0).sum())


# ----------------------------------------------------------------------------
# 基本面近远月强弱
# ----------------------------------------------------------------------------
def compute_near_far_fundamental(product: str, cont: pd.DataFrame, daily: pd.DataFrame,
                                 weekly: pd.DataFrame, monthly: pd.DataFrame):
    df = cont[cont["product"] == product][["date", "close"]].sort_values("date").reset_index(drop=True)
    comps = []

    if product == "SS":
        f = daily[["date", "ss_spot_304", "ss300_margin_fit"]].copy()
        df = pd.merge_asof(df, f, on="date", direction="backward")
        df["basis_pct"] = (df["ss_spot_304"] - df["close"]) / df["close"]
        z_basis = rolling_z(df["basis_pct"], 250, 120)
        c_basis = 0.6 * safe_tanh(z_basis / 1.2) + 0.4 * safe_tanh(df["basis_pct"] / 0.04)

        w = weekly[["date", "ss_inv_300"]].dropna().copy()
        w["chg4"] = w["ss_inv_300"] - w["ss_inv_300"].shift(4)
        w["asof"] = w["date"]
        df = pd.merge_asof(df, w[["date", "ss_inv_300", "chg4", "asof"]], on="date", direction="backward")
        inv_fresh = (df["date"] - df["asof"]).dt.days <= 28
        c_inv = pd.Series(np.where(inv_fresh, -safe_tanh(df["chg4"] / 30000.0), 0.0), index=df.index)
        inv_active = inv_fresh.fillna(False)

        c_margin = -safe_tanh(df["ss300_margin_fit"] / 0.06)
        margin_active = df["ss300_margin_fit"].notna()

        m = monthly[["date", "ss_out_300"]].dropna().copy()
        m["yoy"] = m["ss_out_300"].pct_change(12)
        m["asof"] = m["date"]
        df = pd.merge_asof(df, m[["date", "yoy", "asof"]].rename(columns={"asof": "asof_m"}), on="date", direction="backward")
        sup_fresh = (df["date"] - df["asof_m"]).dt.days <= 50
        c_sup = pd.Series(np.where(sup_fresh, -safe_tanh(df["yoy"].fillna(0) / 0.08), 0.0), index=df.index)
        sup_active = sup_fresh.fillna(False) & df["yoy"].notna()

        weights = {"现货基差": 0.40, "库存变化": 0.25, "成本利润": 0.20, "供给增速": 0.15}
        comp_defs = [
            ("现货基差", c_basis, pd.Series(True, index=df.index), weights["现货基差"]),
            ("库存变化", c_inv, inv_active, weights["库存变化"]),
            ("成本利润", c_margin, margin_active, weights["成本利润"]),
            ("供给增速", c_sup, sup_active, weights["供给增速"]),
        ]
    else:
        f = daily[["date", "npi_high", "npi_north_cost", "npi_south_cost"]].copy()
        df = pd.merge_asof(df, f, on="date", direction="backward")
        df["npi_equiv"] = df["npi_high"] * 100
        df["prem_pct"] = (df["close"] - df["npi_equiv"]) / df["npi_equiv"]
        z_prem = rolling_z(df["prem_pct"], 250, 120)
        c_val = -(0.6 * safe_tanh(z_prem / 1.2) + 0.4 * safe_tanh((df["prem_pct"] - 0.12) / 0.08))

        inv = monthly.set_index("date")["npi_inv_total"].dropna()
        inv_feat = pd.DataFrame({
            "npi_inv_total": inv,
            "chg3": inv - inv.shift(3),
            "yoy": inv / inv.shift(12) - 1,
        }).reset_index()
        inv_feat["asof"] = inv_feat["date"]
        df = pd.merge_asof(df, inv_feat, on="date", direction="backward")
        inv_fresh = (df["date"] - df["asof"]).dt.days <= 45
        raw_inv = 0.5 * safe_tanh(df["chg3"] / 4.0) + 0.5 * safe_tanh(df["yoy"] / 0.30)
        c_inv = pd.Series(np.where(inv_fresh, -raw_inv, 0.0), index=df.index)
        inv_active = inv_fresh.fillna(False) & df["chg3"].notna()

        avg_cost = 0.5 * (df["npi_north_cost"] + df["npi_south_cost"])
        df["margin_pct"] = (df["npi_high"] - avg_cost) / df["npi_high"]
        c_margin = -safe_tanh(df["margin_pct"] / 0.08)
        margin_active = df["margin_pct"].notna()

        m = monthly[["date", "npi_cn_total_metal", "npi_import_metal"]].dropna().copy()
        m["supply"] = m["npi_cn_total_metal"] + m["npi_import_metal"]
        m["sup_yoy"] = m["supply"].pct_change(12)
        m["asof"] = m["date"]
        df = pd.merge_asof(df, m[["date", "sup_yoy", "asof"]].rename(columns={"asof": "asof_m"}), on="date", direction="backward")
        sup_fresh = (df["date"] - df["asof_m"]).dt.days <= 50
        c_sup = pd.Series(np.where(sup_fresh, -safe_tanh(df["sup_yoy"].fillna(0) / 0.15), 0.0), index=df.index)
        sup_active = sup_fresh.fillna(False) & df["sup_yoy"].notna()

        weights = {"镍铁升水": 0.35, "库存变化": 0.30, "成本利润": 0.20, "供给增速": 0.15}
        comp_defs = [
            ("镍铁升水", c_val, pd.Series(True, index=df.index), weights["镍铁升水"]),
            ("库存变化", c_inv, inv_active, weights["库存变化"]),
            ("成本利润", c_margin, margin_active, weights["成本利润"]),
            ("供给增速", c_sup, sup_active, weights["供给增速"]),
        ]

    # 仅用有效成分重新归一化权重，避免滞后指标把总分机械拖向0
    num = pd.Series(0.0, index=df.index)
    den = pd.Series(0.0, index=df.index)
    for name, sc, active, w in comp_defs:
        sc = sc.fillna(0.0)
        act = active.fillna(False).astype(float)
        num += sc * act * w
        den += act * w
    df["nf_score"] = (num / den.replace(0, np.nan)).fillna(0.0)
    score_series = pd.Series(df["nf_score"].values, index=df["date"])

    last = df.iloc[-1]
    last_date = last["date"]
    detail_comps = []
    if product == "SS":
        basis_val = float(last["ss_spot_304"]) - float(last["close"])
        readings = {
            "现货基差": f"现货-期货基差 {basis_val:+.0f} 元/吨（{last['basis_pct']*100:+.1f}%），250日z {z_basis.iloc[-1]:+.2f}" if not pd.isna(z_basis.iloc[-1]) else f"基差 {basis_val:+.0f} 元/吨",
            "库存变化": (f"300系库存 {last['ss_inv_300']/1e4:.1f} 万吨，4周变化 {last['chg4']/1e4:+.1f} 万吨（截至 {last['asof'].date()}）"
                       if bool(inv_active.iloc[-1]) else f"源表库存截至 2026-07-03，滞后超过28天，暂不计分"),
            "成本利润": f"现货相对拟合成本利润率 {last['ss300_margin_fit']*100:+.1f}%，高利润→近月供应弹性偏空" if not pd.isna(last["ss300_margin_fit"]) else "—",
            "供给增速": (f"300系月产同比 {last['yoy']*100:+.1f}%" if bool(sup_active.iloc[-1]) else f"月度产量数据滞后，暂不计分"),
        }
        extra_raw = {
            "basis_pct": round(float(last["basis_pct"]) * 100, 2),
            "basis": round(float(basis_val), 0),
            "margin_pct": round(float(last["ss300_margin_fit"]) * 100, 2) if not pd.isna(last["ss300_margin_fit"]) else None,
            "inv_date": last["asof"].strftime("%Y-%m-%d") if not pd.isna(last["asof"]) else None,
            "yoy": round(float(last["yoy"]) * 100, 2) if not pd.isna(last["yoy"]) else None,
        }
    else:
        prem_val = float(last["close"]) - float(last["npi_equiv"])
        readings = {
            "镍铁升水": f"沪镍较NPI折算升水 {last['prem_pct']*100:+.1f}%（{prem_val:+.0f} 元/吨），升水越低近月成本支撑越强",
            "库存变化": (f"镍铁库存 {last['npi_inv_total']:.2f} 万吨，3月 {last['chg3']:+.2f} 万吨、同比 {last['yoy']*100:+.1f}%（截至 {last['asof'].date()}）"
                       if bool(inv_active.iloc[-1]) else "镍铁库存数据滞后，暂不计分"),
            "成本利润": f"高镍铁平均成本利润率 {last['margin_pct']*100:+.1f}%，高利润→供应弹性偏空" if not pd.isna(last["margin_pct"]) else "—",
            "供给增速": (f"中国NPI+镍铁进口金属量同比 {last['sup_yoy']*100:+.1f}%" if bool(sup_active.iloc[-1]) else "月度供给数据滞后，暂不计分"),
        }
        extra_raw = {
            "prem_pct": round(float(last["prem_pct"]) * 100, 2),
            "premium": round(prem_val, 0),
            "margin_pct": round(float(last["margin_pct"]) * 100, 2) if not pd.isna(last["margin_pct"]) else None,
            "inv_date": last["asof"].strftime("%Y-%m-%d") if not pd.isna(last["asof"]) else None,
            "yoy": round(float(last["sup_yoy"]) * 100, 2) if not pd.isna(last["sup_yoy"]) else None,
        }

    for name, sc, active, w in comp_defs:
        act = bool(active.iloc[-1])
        val = float(sc.iloc[-1]) if not pd.isna(sc.iloc[-1]) else 0.0
        detail_comps.append({
            "name": name,
            "score": round(val * 100, 1) if act else None,
            "weight": int(w * 100),
            "active": act,
            "reading": readings[name],
        })

    total = float(last["nf_score"]) * 100
    if total >= 20:
        label, tone = "近月偏强 · Backwardation 倾向", "bull"
    elif total <= -20:
        label, tone = "远月偏强 · Contango 倾向", "bear"
    elif total >= 5:
        label, tone = "近远月均衡 · 略偏近强", "neutral"
    elif total <= -5:
        label, tone = "近远月均衡 · 略偏远强", "neutral"
    else:
        label, tone = "近远月强弱均衡", "neutral"
    detail = {
        "date": fmt_date(last_date),
        "score": round(total, 1),
        "label": label,
        "tone": tone,
        "components": detail_comps,
        "raw": extra_raw,
        "note": "正分=近月相对偏强（利于正套：买近卖远）；负分=远月相对偏强（利于反套：卖近买远）。滞后指标自动剔除并重新归一化权重。",
    }
    return score_series * 100.0, detail


# ----------------------------------------------------------------------------
# 主逻辑
# ----------------------------------------------------------------------------
def build_calendar_v2(product: str, contracts: pd.DataFrame, cont: pd.DataFrame,
                      daily: pd.DataFrame, weekly: pd.DataFrame, monthly: pd.DataFrame):
    d = contracts[contracts["product"] == product].copy()
    close = d.pivot(index="date", columns="contract", values="close").sort_index()
    volume = d.pivot(index="date", columns="contract", values="volume").sort_index()
    hold = d.pivot(index="date", columns="contract", values="hold").sort_index()
    months = sorted([c for c in close.columns if c.startswith(product)])
    month_num = {c: int(c[2:4]) * 12 + int(c[4:6]) for c in months}
    expiry_map = {c: pd.Timestamp(year=2000 + int(c[2:4]), month=int(c[4:6]), day=15) for c in months}
    vol20 = volume.rolling(20, min_periods=5).mean()
    hold5 = hold.rolling(5, min_periods=1).mean()

    # 基本面近远月强弱（按日期序列）
    nf_series, nf_detail = compute_near_far_fundamental(product, cont, daily, weekly, monthly)

    pair_cache = {}

    def get_pair(near: str, far: str):
        key = (near, far)
        if key in pair_cache:
            return pair_cache[key]
        common = close.index[close[near].notna() & close[far].notna()]
        if len(common) == 0:
            pair_cache[key] = None
            return None
        nc = close.loc[common, near].astype(float)
        fc = close.loc[common, far].astype(float)
        spread = nc - fc
        z = rolling_z(spread, 40, 25)
        gap_m = month_num[far] - month_num[near]
        carry_annual = ((fc / nc) - 1) * 12 / gap_m
        carry_cost_points = nc * FULL_CARRY[product] * gap_m / 12 + ARB_COST[product]
        arb_gap = spread + carry_cost_points  # >0 未到窗口；<=0 远月升水已覆盖成本
        res = {
            "near": near, "far": far, "spread": spread, "z": z,
            "carry_annual": carry_annual, "carry_cost_points": carry_cost_points,
            "arb_gap": arb_gap, "near_close": nc, "far_close": fc, "gap_m": gap_m,
        }
        pair_cache[key] = res
        return res

    # ---- 每日按持仓量选主力、次主力 ----
    dates = list(close.index)
    selected = []
    cur_pair = None
    for dt in dates:
        cands = []
        for c in months:
            if dt not in close.index or pd.isna(close.at[dt, c]):
                continue
            if (expiry_map[c] - dt).days <= 15:
                continue
            hv = hold5.at[dt, c] if dt in hold5.index else np.nan
            vv = vol20.at[dt, c] if dt in vol20.index else np.nan
            if pd.isna(hv) or pd.isna(vv) or vv < 50:
                continue
            cands.append((hv, c))
        if len(cands) < 2:
            selected.append(None)
            cur_pair = None
            continue
        cands.sort(reverse=True)
        top2 = sorted([cands[0][1], cands[1][1]], key=lambda x: month_num[x])
        pair = (top2[0], top2[1])
        # 若原主次主力仍在前二且流动性未明显衰减，保持粘性
        if cur_pair and pair != cur_pair:
            cur_set = {c for _, c in cands[:2]}
            if cur_pair[0] in cur_set and cur_pair[1] in cur_set:
                pair = cur_pair
        cur_pair = pair
        selected.append(pair)

    def z_only_rule(z, cur):
        if np.isnan(z):
            return cur
        if cur == 0:
            if z >= 1.5:
                return -1
            if z <= -1.5:
                return 1
            return 0
        if cur == 1:
            return 0 if z >= -0.3 else 1
        return 0 if z <= 0.3 else -1

    def run_main_next_backtest(use_fundamental: bool, use_arb: bool):
        pos_list, pnl_list, ret_list = [], [], []
        cur = 0
        prev_pair = None
        for i, dt in enumerate(dates):
            pair = selected[i]
            if pair is None or i + 1 >= len(dates):
                pos_list.append(0); pnl_list.append(0.0); ret_list.append(0.0)
                cur = 0; prev_pair = pair
                continue
            p = get_pair(*pair)
            if p is None or dt not in p["spread"].index:
                pos_list.append(0); pnl_list.append(0.0); ret_list.append(0.0)
                cur = 0; prev_pair = pair
                continue
            old_cur = cur
            if pair != prev_pair:
                cur = 0
            z = p["z"].get(dt, np.nan)
            nf = float(nf_series.get(dt, 0.0))
            expiring = (expiry_map[pair[0]] - dt).days <= 12
            if expiring:
                new_pos = 0
            elif use_arb and bool(p["arb_gap"].get(dt, 1e9) <= 0):
                new_pos = 1  # 无风险窗口：买近卖远，持有至收敛
            elif not use_fundamental:
                new_pos = z_only_rule(z, cur)
            else:
                if cur == 0:
                    if z <= -1.5 and nf >= -15:
                        new_pos = 1
                    elif z >= 1.5 and nf <= 15:
                        new_pos = -1
                    else:
                        new_pos = 0
                elif cur == 1:
                    new_pos = 0 if (z >= -0.3 or nf <= -30) else 1
                else:
                    new_pos = 0 if (z <= 0.3 or nf >= 30) else -1
            sp_t = p["spread"].get(dt, np.nan)
            sp_next = p["spread"].get(dates[i + 1], np.nan)
            pnl_pts = 0.0 if (np.isnan(sp_t) or np.isnan(sp_next)) else new_pos * (sp_next - sp_t)
            turn = abs(new_pos - cur)
            if pair != prev_pair and old_cur != 0:
                turn += abs(old_cur)
            pnl_pts -= turn * COST_SPREAD[product]
            margin = MARGIN_RATE * CONTRACT_MULT[product] * (float(p["near_close"].get(dt, np.nan)) + float(p["far_close"].get(dt, np.nan)))
            ret = 0.0 if (np.isnan(margin) or margin <= 0) else pnl_pts * CONTRACT_MULT[product] / margin
            pos_list.append(new_pos); pnl_list.append(pnl_pts * CONTRACT_MULT[product]); ret_list.append(ret)
            cur = new_pos; prev_pair = pair
        pos = pd.Series(pos_list, index=dates)
        ret = pd.Series(ret_list, index=dates)
        mask = pd.DatetimeIndex(dates) >= pd.Timestamp("2024-01-01")
        return pos[mask], ret[mask]

    pos_enh, ret_enh = run_main_next_backtest(True, True)
    pos_base, ret_base = run_main_next_backtest(False, False)
    stats_enh = perf_stats(ret_enh, trades=count_trades(pos_enh), exposure=pos_enh)
    stats_base = perf_stats(ret_base, trades=count_trades(pos_base), exposure=pos_base)
    hist = {
        "dates": [fmt_date(x) for x in ret_enh.index],
        "equity": arr((1 + ret_enh).cumprod().values, 4),
        "equity_base": arr((1 + ret_base).cumprod().values, 4),
        "position": arr(pos_enh.values, 0),
        "stats": stats_enh,
        "base_stats": stats_base,
    }
    backtest = {"dates": hist["dates"], "equity": hist["equity"], "stats": stats_enh, "base_stats": stats_base}

    # ---- 最新主力-次主力快照 ----
    latest_date = max(close.index[close.notna().any(axis=1)])
    latest_pair = None
    for i in range(len(dates) - 1, -1, -1):
        if selected[i] is not None:
            latest_pair = selected[i]
            latest_dt = dates[i]
            break
    near, far = latest_pair
    p = get_pair(near, far)
    # 保证取到含最新日期的数据
    if latest_dt not in p["spread"].index:
        latest_dt = p["spread"].index[-1]
    sp_last = float(p["spread"].loc[latest_dt])
    sp_prev = float(p["spread"].shift(1).loc[latest_dt])
    z_last = float(p["z"].loc[latest_dt]) if not pd.isna(p["z"].loc[latest_dt]) else 0.0
    carry_last = float(p["carry_annual"].loc[latest_dt])
    cost_pts = float(p["carry_cost_points"].loc[latest_dt])
    arb_gap = float(p["arb_gap"].loc[latest_dt])
    arb_open = arb_gap <= 0
    nf_score = float(nf_series.loc[:latest_dt].iloc[-1])
    near_px = float(p["near_close"].loc[latest_dt])
    far_px = float(p["far_close"].loc[latest_dt])
    liq = float(min(vol20[near].dropna().iloc[-1], vol20[far].dropna().iloc[-1]))
    oi = int(min(hold[near].dropna().iloc[-1], hold[far].dropna().iloc[-1]))

    if arb_open:
        sig_label, sig_code = "无风险窗口开启 · 买近卖远", "arb"
        resonance = "无风险"
        reason = f"远月升水已覆盖持有成本，理论无风险价差 {cost_pts:.0f} 元/吨，当前价差可锁定 {(-arb_gap):.0f} 元/吨超额。"
    elif z_last >= 1.5:
        if nf_score <= 15:
            sig_label, sig_code = "反套 · 卖近买远", "short"
            resonance = "共振" if nf_score <= -15 else "中性"
            reason = f"价差处于均值上方 {z_last:.2f}σ，近月相对偏强；基本面近远月评分 {nf_score:+.1f}，未与反套方向冲突。"
        else:
            sig_label, sig_code = "z偏高但与基本面背离 · 暂缓", "flat"
            resonance = "背离"
            reason = f"z={z_last:.2f} 指向反套，但基本面近月偏强（{nf_score:+.1f}），近月可能继续强于远月，暂不逆势做空价差。"
    elif z_last <= -1.5:
        if nf_score >= -15:
            sig_label, sig_code = "正套 · 买近卖远", "long"
            resonance = "共振" if nf_score >= 15 else "中性"
            reason = f"价差处于均值下方 {abs(z_last):.2f}σ，近月相对偏弱；基本面近远月评分 {nf_score:+.1f}，未与正套方向冲突。"
        else:
            sig_label, sig_code = "z偏低但与基本面背离 · 暂缓", "flat"
            resonance = "背离"
            reason = f"z={abs(z_last):.2f} 指向正套，但基本面远月偏强（{nf_score:+.1f}），近月可能继续弱于远月，暂不逆势做多价差。"
    else:
        sig_label, sig_code = "观望", "flat"
        resonance = "中性"
        reason = f"价差 z={z_last:.2f} 位于均值通道内；远月升水距覆盖持有成本还差 {arb_gap:.0f} 元/吨，无风险窗口未开启。"

    # 当前主力-次主力价差历史图
    tail = p["spread"].tail(180)
    mean = p["spread"].rolling(40, min_periods=25).mean().reindex(tail.index)
    sd = p["spread"].rolling(40, min_periods=25).std().reindex(tail.index)
    chart = {
        "dates": [fmt_date(x) for x in tail.index],
        "spread": arr(tail.values, 1),
        "mean": arr(mean.values, 1),
        "upper": arr((mean + 1.5 * sd).values, 1),
        "lower": arr((mean - 1.5 * sd).values, 1),
        "z": arr(p["z"].reindex(tail.index).values, 2),
        "arb_floor": arr(np.full(len(tail), -cost_pts), 1),
    }

    main_next = {
        "near": near, "far": far,
        "near_price": round(near_px, 0), "far_price": round(far_px, 0),
        "spread": round(sp_last, 1), "spread_chg": round(sp_last - sp_prev, 1),
        "z": round(z_last, 2),
        "signal": sig_label, "signal_code": sig_code,
        "resonance": resonance,
        "reason": reason,
        "carry_annual": round(carry_last * 100, 2),
        "full_carry": round(FULL_CARRY[product] * 100, 1),
        "carry_gap": round((FULL_CARRY[product] - carry_last) * 100, 2),
        "carry_cost_points": round(cost_pts, 1),
        "far_ceiling": round(near_px + cost_pts, 1),
        "arb_gap_points": round(arb_gap, 1),
        "arb_window": bool(arb_open),
        "arb_status": "窗口开启" if arb_open else "未开启",
        "arb_cost": ARB_COST[product],
        "fundamental_score": round(nf_score, 1),
        "liquidity": int(liq),
        "open_interest": oi,
        "chart": chart,
        "stats": stats_enh,
    }

    # ---- 全期限相邻合约无风险窗口扫描 ----
    scan = []
    for n, f in zip(months[:-1], months[1:]):
        if month_num[f] - month_num[n] != 1:
            continue
        p2 = get_pair(n, f)
        if p2 is None or len(p2["spread"]) < 45:
            continue
        last_dt = p2["spread"].index[-1]
        if last_dt < latest_date - pd.Timedelta(days=10):
            continue
        near_liq = float(vol20[n].reindex([latest_date]).ffill().iloc[-1]) if latest_date in close.index else np.nan
        far_liq = float(vol20[f].reindex([latest_date]).ffill().iloc[-1]) if latest_date in close.index else np.nan
        liq2 = min(near_liq, far_liq) if not (np.isnan(near_liq) or np.isnan(far_liq)) else 0.0
        if liq2 < 300:
            continue
        if pd.isna(close.at[latest_date, n]) or pd.isna(close.at[latest_date, f]) if latest_date in close.index else True:
            continue
        sp = float(p2["spread"].loc[latest_date]) if latest_date in p2["spread"].index else float(p2["spread"].iloc[-1])
        dt_use = latest_date if latest_date in p2["spread"].index else p2["spread"].index[-1]
        zz = float(p2["z"].loc[dt_use]) if not pd.isna(p2["z"].loc[dt_use]) else 0.0
        ca = float(p2["carry_annual"].loc[dt_use])
        cp = float(p2["carry_cost_points"].loc[dt_use])
        ag = float(p2["arb_gap"].loc[dt_use])
        scan.append({
            "near": n, "far": f,
            "spread": round(sp, 1),
            "spread_chg": round(sp - float(p2["spread"].shift(1).loc[dt_use]), 1),
            "z": round(zz, 2),
            "carry_annual": round(ca * 100, 2),
            "full_carry": round(FULL_CARRY[product] * 100, 1),
            "carry_cost_points": round(cp, 1),
            "arb_gap_points": round(ag, 1),
            "arb_window": bool(ag <= 0),
            "arb_status": "窗口开启" if ag <= 0 else "未开启",
            "liquidity": int(liq2),
            "near_price": round(float(close.at[latest_date, n]), 0) if latest_date in close.index else None,
            "far_price": round(float(close.at[latest_date, f]), 0) if latest_date in close.index else None,
        })
    scan.sort(key=lambda r: r["arb_gap_points"])

    # 期限结构年化升水序列（供单边策略 carry 因子）
    term_carry = pd.Series(np.nan, index=close.index)
    for i, dt in enumerate(dates):
        pair = selected[i]
        if pair is None:
            continue
        p2 = get_pair(*pair)
        if p2 is not None and dt in p2["carry_annual"].index:
            term_carry.loc[dt] = p2["carry_annual"].loc[dt]

    return {
        "full_carry": FULL_CARRY[product] * 100,
        "arb_cost": ARB_COST[product],
        "main_next": main_next,
        "pairs": scan,
        "history": hist,
        "backtest": backtest,
        "fundamental": nf_detail,
        "fundamental_series": {
            "dates": [fmt_date(x) for x in nf_series[nf_series.index >= pd.Timestamp("2023-01-01")].index],
            "score": arr(nf_series[nf_series.index >= pd.Timestamp("2023-01-01")].values, 1),
        },
        "term_carry": term_carry,
    }
