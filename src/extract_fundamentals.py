"""解析《铬镍不锈数据库》Excel，输出清洗后的基本面时间序列。

Excel 内存在多组横向并列、部分倒序排列的数据块，本模块按已知表头位置精确提取，
统一转换为长表/宽表 CSV，并生成最新快照 JSON 供策略与看板使用。
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd

import db

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
EXCEL_PATH = DATA_DIR / "铬镍不锈数据库-202612.22.xlsx"


def _num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    return np.nan


def _dt(v):
    if isinstance(v, dt.datetime):
        return pd.Timestamp(v.date())
    return pd.NaT


def _sheet_rows(wb, name: str):
    ws = wb[name]
    return [list(r) for r in ws.iter_rows(values_only=True)]


def _cell(row, idx):
    return row[idx] if idx < len(row) else None


def _series_from_block(rows, date_col, value_cols, min_date="2015-01-01"):
    """按列号提取一个时间序列块；自动兼容升序/降序、重复日期。"""
    recs = []
    for r in rows:
        d = _dt(_cell(r, date_col))
        if pd.isna(d) or d < pd.Timestamp(min_date):
            continue
        rec = {"date": d}
        has = False
        for out_name, col, zero_as_nan in value_cols:
            v = _num(_cell(r, col))
            if zero_as_nan and v == 0:
                v = np.nan
            rec[out_name] = v
            has = has or not pd.isna(v)
        if has:
            recs.append(rec)
    if not recs:
        return pd.DataFrame(columns=["date"])
    df = pd.DataFrame(recs)
    return df.groupby("date", as_index=False).last().sort_values("date")


def load_ss_spot(rows):
    # A列日期，第8列 304/2B 2.0mm 无锡汇总价
    return _series_from_block(rows, 0, [("ss_spot_304", 7, True)], "2019-01-01")


def load_npi_price(rows):
    # A列日期；C低镍出厂；F印尼远期现货；G高镍到厂（元/镍点）
    return _series_from_block(
        rows, 0,
        [("npi_low", 2, True), ("npi_indo_fwd", 5, True), ("npi_high", 6, True)],
        "2015-01-01",
    )


def load_feni_price(rows):
    # A列日期；B列 水淬镍（15-22%Ni 印尼产）市场价，元/镍点
    return _series_from_block(rows, 0, [("feni_price", 1, True)], "2019-01-01")


def load_npi_cost(rows):
    # 第二个数据块 J:U（J=第10列日期；Q=17北方成本 R=18南方成本 S=19现货 T=20北方利润 U=21南方利润）
    # 源表缺失值常以 0 占位，价格/成本列将 0 视作缺失
    return _series_from_block(
        rows, 9,
        [("npi_north_cost", 16, True), ("npi_south_cost", 17, True),
         ("npi_cost_spot", 18, True), ("npi_north_profit", 19, False),
         ("npi_south_profit", 20, False)],
        "2020-01-01",
    )


def load_fecr(rows):
    # A日期；B/C港口铬矿现货；G/H高碳铬铁内蒙/广西价；I/J北方/南方成本；K/L利润
    return _series_from_block(
        rows, 0,
        [("cr_ore_tianjin", 1, True), ("cr_ore_qinzhou", 2, True),
         ("fecr_price_north", 6, True), ("fecr_price_south", 7, True),
         ("fecr_cost_north", 8, True), ("fecr_cost_south", 9, True),
         ("fecr_profit_north", 10, False), ("fecr_profit_south", 11, False)],
        "2019-01-01",
    )


def load_ss_cost(rows):
    # 数据块 G:S（G=第7列日期；H=第8列冷轧300系成本；O=第15列冷轧300系利润）
    return _series_from_block(
        rows, 6,
        [("ss300_cost_model", 7, True), ("ss300_profit_model", 14, False)],
        "2019-01-01",
    )


def load_npi_inventory(rows):
    # A日期；B=总实物量（万吨）；F=中高镍实物量（万吨）；C/G 为对应的镍金属量
    return _series_from_block(
        rows, 0,
        [("npi_inv_total", 1, False), ("npi_inv_midhigh", 5, False)],
        "2015-01-01",
    )


def load_ss_inventory(rows):
    # A日期；C=总库存，D=200系，E=300系，F=400系（吨）
    return _series_from_block(
        rows, 0,
        [("ss_inv_total", 1, True), ("ss_inv_200", 2, True),
         ("ss_inv_300", 3, True), ("ss_inv_400", 4, True)],
        "2019-01-01",
    )


def load_chrome_port_inventory(rows):
    # 右侧日历矩阵：第18列日期(2026)，第19-25列分别2020-2026年
    recs = []
    for r in rows[1:]:
        d = _dt(_cell(r, 17))
        if pd.isna(d):
            continue
        for year, col in zip(range(2020, 2027), range(18, 25)):
            v = _num(_cell(r, col))
            if not pd.isna(v):
                recs.append({"date": pd.Timestamp(year=year, month=d.month, day=d.day), "chrome_port_inv": v})
    if not recs:
        return pd.DataFrame(columns=["date", "chrome_port_inv"])
    df = pd.DataFrame(recs).drop_duplicates("date").sort_values("date")
    return df


def load_ss_output(rows):
    # A日期；B 200系，C 300系，D 400系，E 总产量，F 印尼（吨/月）
    return _series_from_block(
        rows, 0,
        [("ss_out_200", 1, False), ("ss_out_300", 2, False), ("ss_out_400", 3, False),
         ("ss_out_total", 4, False)],
        "2019-01-01",
    )


def load_fecr_output(rows):
    # B列日期；C高碳铬铁，D中低微碳，E总产量
    return _series_from_block(
        rows, 1,
        [("fecr_out_high", 2, False), ("fecr_out_total", 4, False)],
        "2019-01-01",
    )


def load_ss_demand(rows):
    # 最近月份块 Q:Y：第17列日期(索引16)，18产量，19进口，20出口，21社会库存，22工厂库存，24表观消费
    return _series_from_block(
        rows, 16,
        [("ss_demand_apparent", 23, False), ("ss_out_month", 17, False),
         ("ss_import_month", 18, False), ("ss_export_month", 19, False)],
        "2019-01-01",
    )


def load_npi_domestic_output(rows):
    # 第二块 K:Y：第12列日期(idx 11)，13低镍实物，15低镍金属，19高镍实物，20高镍金属，22总实物，23总金属（吨）
    return _series_from_block(
        rows, 11,
        [("npi_cn_low_phys", 12, False), ("npi_cn_low_metal", 14, False),
         ("npi_cn_high_phys", 18, False), ("npi_cn_high_metal", 19, False),
         ("npi_cn_total_phys", 21, False), ("npi_cn_total_metal", 22, False)],
        "2019-01-01",
    )


def load_npi_indonesia_output(rows):
    # 第二块 I:N：第9列日期(idx 8)，10实物，11金属（吨）
    return _series_from_block(
        rows, 8,
        [("npi_id_phys", 9, False), ("npi_id_metal", 10, False)],
        "2019-01-01",
    )


def load_npi_trade(rows):
    # 第二块 H:M：第8列日期(idx 7)，9进口金属(吨)，10出口，11进口实物，12印尼进口实物
    return _series_from_block(
        rows, 7,
        [("npi_import_metal", 8, False), ("npi_import_phys", 10, False),
         ("npi_import_from_id", 11, False)],
        "2019-01-01",
    )


def load_chrome_ore_import(rows):
    # B列日期；I列(索引8)进口合计（吨）
    return _series_from_block(
        rows, 1,
        [("cr_ore_import", 8, False)],
        "2019-01-01",
    )


def load_fecr_trade(rows):
    # B列日期；C进口，D出口，E净进口（吨）
    return _series_from_block(
        rows, 1,
        [("fecr_import", 2, False), ("fecr_export", 3, False), ("fecr_net_import", 4, False)],
        "2019-01-01",
    )


def load_rawmix_monthly(wb):
    """提取镍系原料结构月度数据：废不锈钢使用量/占比、国产高/低镍铁产量与品位。"""
    rows = _sheet_rows(wb, "废不锈钢使用量")
    usage, ratio = {}, {}
    for r in rows:
        d = _dt(_cell(r, 0))
        if pd.notna(d):
            u200, u300 = _num(_cell(r, 1)), _num(_cell(r, 2))
            if not (pd.isna(u200) and pd.isna(u300)):
                usage[d] = {"scrap_use_200": u200, "scrap_use_300": u300}
        d2 = _dt(_cell(r, 14))
        if pd.notna(d2):
            r300, r200, r400 = _num(_cell(r, 15)), _num(_cell(r, 16)), _num(_cell(r, 17))
            if not (pd.isna(r300) and pd.isna(r200) and pd.isna(r400)):
                ratio[d2] = {"scrap_ratio_300": r300, "scrap_ratio_200": r200, "scrap_ratio_400": r400}

    prod = {}
    for r in _sheet_rows(wb, "国产镍铁产量（NPI)"):
        d = _dt(_cell(r, 0))
        if pd.isna(d) or d < pd.Timestamp("2015-01-01"):
            continue
        rec = {
            "npi_cn_low_phys": _num(_cell(r, 1)),
            "npi_cn_low_ni_pct": _num(_cell(r, 2)),
            "npi_cn_low_metal": _num(_cell(r, 3)),
            "npi_cn_high_phys": _num(_cell(r, 7)),
            "npi_cn_high_metal": _num(_cell(r, 8)),
            "npi_cn_high_ni_pct": _num(_cell(r, 9)),
        }
        if any(not pd.isna(v) for v in rec.values()):
            prod[d] = rec

    frames = []
    for block in (usage, ratio, prod):
        if block:
            frames.append(pd.DataFrame([{"date": k, **v} for k, v in block.items()]))
    out = merge_on_date(frames) if frames else pd.DataFrame(columns=["date"])
    return out.sort_values("date").reset_index(drop=True)


def merge_on_date(frames):
    out = None
    for df in frames:
        if df is None or df.empty:
            continue
        out = df if out is None else pd.merge(out, df, on="date", how="outer")
    return out.sort_values("date").reset_index(drop=True)


def _latest(df, col):
    sub = df[["date", col]].dropna()
    if sub.empty:
        return None, None
    row = sub.iloc[-1]
    return float(row[col]), row["date"].strftime("%Y-%m-%d")


def _latest_json(df, mapping):
    res = {}
    for key, col in mapping.items():
        val, date = _latest(df, col)
        res[key] = {"value": val, "date": date}
    return res


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.load_workbook(EXCEL_PATH, read_only=True, data_only=True)

    daily_parts = {
        "ss_spot": load_ss_spot(_sheet_rows(wb, "不锈钢价格")),
        "npi_price": load_npi_price(_sheet_rows(wb, "镍铁(NPI)价格")),
        "feni": load_feni_price(_sheet_rows(wb, "镍铁(FENI)价格")),
        "npi_cost": load_npi_cost(_sheet_rows(wb, "中国高镍铁成本利润")),
        "fecr": load_fecr(_sheet_rows(wb, "铬铁生产成本及利润测算")),
        "ss_cost": load_ss_cost(_sheet_rows(wb, "不锈钢成本及利润")),
    }
    daily = merge_on_date(list(daily_parts.values()))

    def _clean_cost_outliers(s: pd.Series, low: float = -0.12, high: float = 0.15,
                             window: int = 61, min_periods: int = 15) -> pd.Series:
        """剔除因原料/电价等分项缺失导致的成本骤降或跳升极值。

        以居中 61 期滚动中位数为基准：低于中位数 12% 以上（分项缺失→成本被低估）
        或高于中位数 15% 以上（异常跳升）视为脏数据，置为缺失后由下游前值填充。
        """
        med = s.rolling(window, center=True, min_periods=min_periods).median()
        dev = s / med - 1.0
        out = s.copy()
        out[(dev < low) | (dev > high)] = np.nan
        return out

    # 1) 铬铁与镍铁成本：忽略缺失分项造成的极低/极高值（含 0 占位和孤立跳变）
    for col in ["fecr_cost_north", "fecr_cost_south"]:
        daily.loc[daily[col] < 5000, col] = np.nan
        daily[col] = _clean_cost_outliers(daily[col], low=-0.12, high=0.15)
    for col in ["npi_north_cost", "npi_south_cost"]:
        daily[col] = _clean_cost_outliers(daily[col], low=-0.12, high=0.15)

    # 2) 利润/利润率统一按“价格−清洗后成本”重算，覆盖源表中缺失价按 0 参与公式的极端值
    daily["npi_north_margin"] = daily["npi_high"] - daily["npi_north_cost"]
    daily["npi_south_margin"] = daily["npi_high"] - daily["npi_south_cost"]
    daily["fecr_north_margin"] = daily["fecr_price_north"] - daily["fecr_cost_north"]
    daily["fecr_south_margin"] = daily["fecr_price_south"] - daily["fecr_cost_south"]
    daily["npi_north_profit"] = daily["npi_north_margin"]
    daily["npi_south_profit"] = daily["npi_south_margin"]
    daily["fecr_profit_north"] = daily["fecr_north_margin"]
    daily["fecr_profit_south"] = daily["fecr_south_margin"]
    daily["ss300_margin_calc"] = daily["ss_spot_304"] - daily["ss300_cost_model"]
    daily = daily.dropna(how="all", subset=[c for c in daily.columns if c != "date"])
    daily.to_csv(DATA_DIR / "fundamentals_daily.csv", index=False, encoding="utf-8-sig")

    weekly = merge_on_date([
        load_ss_inventory(_sheet_rows(wb, "不锈钢库存")),
        load_chrome_port_inventory(_sheet_rows(wb, "铬矿港口库存")),
    ])
    weekly = weekly.dropna(how="all", subset=[c for c in weekly.columns if c != "date"])
    weekly.to_csv(DATA_DIR / "fundamentals_weekly.csv", index=False, encoding="utf-8-sig")

    monthly = merge_on_date([
        load_ss_output(_sheet_rows(wb, "不锈钢产量")),
        load_fecr_output(_sheet_rows(wb, "铬铁产量")),
        load_ss_demand(_sheet_rows(wb, "不锈钢需求")),
        load_npi_inventory(_sheet_rows(wb, "中国镍铁(NPI)库存")),
        load_npi_domestic_output(_sheet_rows(wb, "国产镍铁产量（NPI)")),
        load_npi_indonesia_output(_sheet_rows(wb, "印尼镍铁产量(NPI)")),
        load_npi_trade(_sheet_rows(wb, "中国镍铁进出口")),
        load_chrome_ore_import(_sheet_rows(wb, "铬矿进口量")),
        load_fecr_trade(_sheet_rows(wb, "铬铁进出口")),
    ])
    monthly = monthly.dropna(how="all", subset=[c for c in monthly.columns if c != "date"])
    monthly.to_csv(DATA_DIR / "fundamentals_monthly.csv", index=False, encoding="utf-8-sig")
    rawmix = load_rawmix_monthly(wb)
    rawmix.to_csv(DATA_DIR / "fundamentals_rawmix.csv", index=False, encoding="utf-8-sig")

    latest = {
        "daily": _latest_json(daily, {
            "ss_spot_304": "ss_spot_304", "npi_high": "npi_high", "npi_low": "npi_low",
            "npi_north_cost": "npi_north_cost", "npi_south_cost": "npi_south_cost",
            "npi_north_margin": "npi_north_margin", "npi_south_margin": "npi_south_margin",
            "fecr_price_north": "fecr_price_north", "fecr_price_south": "fecr_price_south",
            "fecr_cost_north": "fecr_cost_north", "fecr_north_margin": "fecr_north_margin",
            "cr_ore_tianjin": "cr_ore_tianjin", "cr_ore_qinzhou": "cr_ore_qinzhou",
            "ss300_cost_model": "ss300_cost_model", "ss300_margin_calc": "ss300_margin_calc",
        }),
        "weekly": _latest_json(weekly, {
            "ss_inv_total": "ss_inv_total", "ss_inv_300": "ss_inv_300", "ss_inv_200": "ss_inv_200",
            "ss_inv_400": "ss_inv_400", "chrome_port_inv": "chrome_port_inv",
        }),
        "monthly": _latest_json(monthly, {
            "ss_out_total": "ss_out_total", "ss_out_300": "ss_out_300",
            "fecr_out_total": "fecr_out_total", "fecr_out_high": "fecr_out_high",
            "ss_demand_apparent": "ss_demand_apparent",
            "npi_inv_total": "npi_inv_total", "npi_inv_midhigh": "npi_inv_midhigh",
            "npi_cn_total_metal": "npi_cn_total_metal", "npi_id_metal": "npi_id_metal",
            "npi_import_metal": "npi_import_metal", "cr_ore_import": "cr_ore_import",
            "fecr_net_import": "fecr_net_import",
        }),
    }
    # 附带完整月度序列，便于看板展示供需与库存趋势
    latest["monthly_series"] = []
    for _, row in monthly.tail(36).iterrows():
        rec = {"date": row["date"].strftime("%Y-%m-%d")}
        for c in monthly.columns:
            if c != "date":
                rec[c] = None if pd.isna(row[c]) else round(float(row[c]), 2)
        latest["monthly_series"].append(rec)

    with open(DATA_DIR / "latest_snapshot.json", "w", encoding="utf-8") as f:
        json.dump(latest, f, ensure_ascii=False, indent=2)

    if db.enabled():
        db.sync_fundamentals(daily, weekly, monthly, rawmix, latest)

    print("daily   :", daily.shape, daily["date"].min().date(), "->", daily["date"].max().date())
    print("weekly  :", weekly.shape)
    print("monthly :", monthly.shape)
    for k, v in latest["daily"].items():
        print(f"  {k:22s} {v['value']}  ({v['date']})")
    for k, v in latest["weekly"].items():
        print(f"  {k:22s} {v['value']}  ({v['date']})")
    for k, v in latest["monthly"].items():
        print(f"  {k:22s} {v['value']}  ({v['date']})")


if __name__ == "__main__":
    main()
