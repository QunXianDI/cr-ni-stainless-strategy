"""构建镍全产业链交互图谱（自包含 HTML）"""
import json
import os
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd

import db

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
WORKBOOK = Path(
    r"c:\Users\Ray Li\.trae-cn\attachments\293be839-16eb-461b-af8c-bc6707dc138d_65ef221c-1c71-415d-b71b-55d79511d3be_镍系源数据-24.07.31.xlsx"
)


def monthly_points(s: pd.Series, ndigits: int = 1):
    s = pd.to_numeric(s, errors="coerce").replace(0, np.nan).dropna()
    s.index = pd.to_datetime(s.index)
    m = s.groupby(s.index.to_period("M")).last().sort_index()
    pts = [[str(p), round(float(v), ndigits)] for p, v in m.items()]
    return pts


def workbook_monthly(sheet: str, col: int, ndigits: int = 1):
    wb = openpyxl.load_workbook(WORKBOOK, read_only=True, data_only=True)
    ws = wb[sheet]
    rows = []
    for r in ws.iter_rows(min_row=2, values_only=True):
        if r[0] is None or r[col - 1] is None:
            continue
        try:
            dt = pd.to_datetime(r[0])
        except Exception:
            continue
        v = pd.to_numeric(r[col - 1], errors="coerce")
        if pd.isna(v) or v == 0:
            continue
        rows.append((dt, float(v)))
    wb.close()
    if not rows:
        return []
    s = pd.Series([v for _, v in rows], index=[d for d, _ in rows]).sort_index()
    return monthly_points(s, ndigits)


def db_daily():
    df = db.read_table_or_csv("fundamentals_daily", ROOT / "data/fundamentals_daily.csv", parse_dates=["date"])
    return df.set_index("date").sort_index()


def futures_continuous():
    df = db.read_table_or_csv("futures_continuous", ROOT / "data/futures_continuous.csv", parse_dates=["date"])
    return df


def build_series():
    daily = db_daily()
    fut = futures_continuous()
    series = {}

    def add(key, name, unit, pts, source, ndigits=1):
        series[key] = {
            "name": name,
            "unit": unit,
            "points": pts,
            "source": source,
            "start": pts[0][0] if pts else None,
            "end": pts[-1][0] if pts else None,
        }

    add(
        "ore_cif15",
        "菲律宾红土镍矿 1.5% CIF",
        "美元/湿吨",
        workbook_monthly("镍矿价格走势", 4, 1),
        "SMM · 镍系源数据",
    )
    add(
        "ore_fob15",
        "菲律宾红土镍矿 1.5% FOB",
        "美元/湿吨",
        workbook_monthly("镍矿价格走势", 9, 1),
        "SMM · 镍系源数据",
    )
    add(
        "npi_cn",
        "国内高镍铁 NPI 8–12%",
        "元/镍点",
        monthly_points(daily["npi_high"], 1),
        "SMM · 数据库日度",
    )
    add(
        "npi_id",
        "印尼高镍铁（远期/到港）",
        "元/镍点",
        monthly_points(daily["npi_indo_fwd"], 1),
        "SMM · 数据库日度",
    )
    add(
        "npi_low",
        "低镍铁 1.5–2%",
        "元/吨",
        monthly_points(daily["npi_low"], 0),
        "SMM · 数据库日度",
    )
    add(
        "feni",
        "水淬镍 FENI",
        "元/镍点",
        monthly_points(daily["feni_price"], 1),
        "SMM · 数据库日度",
    )
    ni = fut[fut["product"] == "NI"].set_index("date")["close"]
    ss = fut[fut["product"] == "SS"].set_index("date")["close"]
    add("ni_fut", "沪镍主力连续", "元/吨", monthly_points(ni, 0), "新浪财经 · akshare")
    add(
        "ni_spot",
        "现货俄镍均价",
        "元/吨",
        workbook_monthly("纯镍基差", 2, 0),
        "SMM · 镍系源数据",
    )
    add("ss_spot", "304/2B 冷轧现货", "元/吨", monthly_points(daily["ss_spot_304"], 0), "SMM · 数据库日度")
    add("ss_fut", "SS 主力连续", "元/吨", monthly_points(ss, 0), "新浪财经 · akshare")
    add(
        "scrap304",
        "废不锈钢 304（含税 8%）",
        "元/吨",
        workbook_monthly("不锈钢成本时序", 7, 0),
        "SMM · 镍系源数据",
    )
    add(
        "fecr",
        "高碳铬铁（内蒙）",
        "元/50基吨",
        monthly_points(daily["fecr_price_north"], 0),
        "SMM · 数据库日度",
    )
    add(
        "cr_ore",
        "铬矿（天津港）",
        "元/吨度",
        monthly_points(daily["cr_ore_tianjin"], 1),
        "SMM · 数据库日度",
    )
    mon = db.read_table_or_csv("fundamentals_monthly", ROOT / "data/fundamentals_monthly.csv", parse_dates=["date"])
    m = mon.dropna(subset=["ss_out_300"]).set_index("date")["ss_out_300"] / 10000.0
    m.index = m.index + pd.offsets.MonthEnd(0)
    add(
        "ss300_out",
        "300系不锈钢月度产量",
        "万吨",
        monthly_points(m, 1),
        "中钢协 / Mysteel · 数据库",
    )
    return series


NODES = [
    {
        "id": "laterite",
        "name": "红土镍矿",
        "alias": "Laterite Ore",
        "stage": 1,
        "icon": "Ni",
        "tag": "露天开采 · 混配",
        "sub": "0.9–1.8% Ni｜印尼 / 菲律宾",
        "color": "#B46232",
        "links": ["npi", "low_npi", "high_ice", "mhp"],
        "processTitle": "采矿与选矿工艺",
        "process": [
            ["剥离与露天开采", "表层剥离后挖掘机采装、矿卡运输；按品位分采分堆，控制 Ni/Fe 比与含水率。"],
            ["破碎筛分与混配", "破碎至合适粒度，按目标品位混配，稳定入窑/入酸浸的原料性质。"],
            ["洗矿与干燥", "菲律宾矿常经洗矿脱泥提高品位；入窑前干燥降低自由水，减少焙烧能耗。"],
            ["海运至冶炼基地", "印尼、菲律宾—中国航线为主；印尼矿经 Morowali、Weda Bay 等园区就地冶炼。"],
        ],
        "params": [
            ["品位", "0.9–1.8% Ni"],
            ["水分", "25–35%"],
            ["主产国", "印尼 / 菲律宾 / 新喀"],
            ["主要去向", "RKEF / HPAL / 高冰镍"],
        ],
        "series": [
            ["ore_cif15", "1.5% CIF"],
            ["ore_fob15", "1.5% FOB"],
        ],
        "override": [57.5, "美元/湿吨", "SMM 12-24 报价"],
        "note": "源表历史序列覆盖 2019-01 至 2022-09；最新公开报价取自 SMM 12-24（Ni 1.5% CIF 约 57.5 美元/湿吨）。",
    },
    {
        "id": "sulfide",
        "name": "硫化镍矿",
        "alias": "Sulfide Ore",
        "stage": 1,
        "icon": "NiS",
        "tag": "地下开采 · 浮选",
        "sub": "镍精矿 5–10% Ni｜金川 / 俄镍",
        "color": "#B46232",
        "links": ["high_ice", "electrolytic"],
        "processTitle": "采选与精矿工艺",
        "process": [
            ["地下 / 露天开采", "主要以地下开采为主，采出硫化镍矿石；金川、俄罗斯诺里尔斯克、加拿大萨德伯里为代表。"],
            ["破碎磨矿", "多段破碎与球磨/半自磨，使镍矿物与脉石单体解离。"],
            ["浮选", "加入捕收剂与起泡剂浮选硫化镍矿物，得到镍精矿（Ni 5–10%、Cu/Co 伴生）。"],
            ["冶炼去向", "精矿送镍精炼厂：火法熔炼高冰镍，或湿法浸出生产电解镍/硫酸镍。"],
        ],
        "params": [
            ["原矿品位", "0.5–2% Ni"],
            ["浮选回收率", "80–90%"],
            ["主要产区", "中国金川 / 俄罗斯 / 加拿大"],
            ["产品", "镍精矿 → 高冰镍 / 电解镍"],
        ],
        "series": [["ni_fut", "沪镍主力（成本锚）"]],
        "proxy": True,
        "note": "库内暂无硫化镍精矿长周期公开报价；以沪镍主力作为镍价锚展示趋势。",
    },
    {
        "id": "npi",
        "name": "高镍铁 NPI",
        "alias": "Nickel Pig Iron",
        "stage": 2,
        "icon": "FeNi",
        "tag": "RKEF 火法",
        "sub": "8–15% Ni｜不锈钢主原料",
        "color": "#1E5B54",
        "links": ["stainless", "feni"],
        "processTitle": "RKEF 回转窑—矿热炉工艺",
        "process": [
            ["配料与干燥", "红土镍矿配焦炭/煤、熔剂，进入干燥窑脱除水分。"],
            ["回转窑预还原", "900–1,100°C 焙砂，Ni/Fe 部分还原，金属化率提升至 85% 以上。"],
            ["矿热炉还原熔炼", "1,500–1,600°C 还原炼出镍铁水，炉渣分离；电耗约 2,500–3,500 kWh/t。"],
            ["精炼脱磷脱硫", "AOD/转炉精炼除杂，浇铸或水淬得到高镍铁（10–15% Ni）。"],
        ],
        "params": [
            ["Ni 回收率", "90–95%"],
            ["电耗", "2,500–3,500 kWh/t"],
            ["吨铁耗矿", "8–10 吨矿 / 吨铁"],
            ["主产区", "印尼 / 内蒙 / 山东 / 福建"],
        ],
        "series": [
            ["npi_cn", "国内 NPI"],
            ["npi_id", "印尼 NPI"],
        ],
        "note": "价格口径：8–12% 高镍铁出厂/到港折算元/镍点；2017 年以来日度数据月度化。",
    },
    {
        "id": "low_npi",
        "name": "低镍铁",
        "alias": "Low-grade NPI",
        "stage": 2,
        "icon": "L-Ni",
        "tag": "低品位 RKEF",
        "sub": "1.5–2% Ni｜200 系原料",
        "color": "#1E5B54",
        "links": ["stainless"],
        "processTitle": "低品位红土镍矿冶炼",
        "process": [
            ["低品位矿配料", "使用 0.9–1.2% Ni 低品位红土镍矿，配焦炭与熔剂。"],
            ["回转窑预还原", "脱除结晶水并预还原，降低矿热炉电耗。"],
            ["矿热炉冶炼", "得到含 Ni 1.5–2% 的低镍铁水，主要供 200 系不锈钢。"],
            ["铁水热装", "可铁水直供不锈钢厂，节省重熔能耗。"],
        ],
        "params": [
            ["Ni 含量", "1.5–2%"],
            ["能耗", "约 2,500–3,500 kWh/t"],
            ["主要用户", "200 系不锈钢"],
            ["经济性", "低镍资源、低镍点成本"],
        ],
        "series": [["npi_low", "低镍铁均价"]],
        "note": "价格口径：低镍生铁 1.5–1.7% 出厂价，元/吨；2020-09 起数据库日度。",
    },
    {
        "id": "high_ice",
        "name": "高冰镍",
        "alias": "Nickel Matte",
        "stage": 2,
        "icon": "Matte",
        "tag": "硫化熔炼 · 转炉吹炼",
        "sub": "75–80% Ni｜高冰镍中间品",
        "color": "#1E5B54",
        "links": ["sulfate", "electrolytic"],
        "processTitle": "红土镍矿 / 硫化矿 → 高冰镍",
        "process": [
            ["硫化熔炼", "红土镍矿配硫磺/黄铁矿，电炉熔炼生成低冰镍（Ni 20–30%）。"],
            ["转炉吹炼", "吹炼脱铁、脱硫，得到高冰镍（Ni 75–80%，含 Cu/Co 少量）。"],
            ["冷却破碎", "水淬/冷却后破碎筛分，作为硫酸镍或电解镍原料。"],
            ["湿法精炼", "高冰镍可送湿法浸出、萃取，生产电池级硫酸镍；或电解生产镍板。"],
        ],
        "params": [
            ["Ni 品位", "75–80%"],
            ["主要工艺", "电炉硫化 + 转炉吹炼"],
            ["核心产区", "印尼（IMIP / Morowali 等）"],
            ["下游", "硫酸镍 / 电解镍"],
        ],
        "series": [["ni_fut", "沪镍主力（成本锚）"]],
        "proxy": True,
        "note": "高冰镍缺少公开长周期报价；现货定价通常以 LME/沪镍为基准并给折扣系数，此处展示沪镍趋势。",
    },
    {
        "id": "mhp",
        "name": "MHP 氢氧化镍钴",
        "alias": "Mixed Hydroxide Precipitate",
        "stage": 2,
        "icon": "MHP",
        "tag": "HPAL 高压酸浸",
        "sub": "Ni 30–40%｜电池镍中间品",
        "color": "#1E5B54",
        "links": ["sulfate"],
        "processTitle": "HPAL 湿法工艺",
        "process": [
            ["矿浆制备", "红土镍矿破碎、浆化，控制固体含量 33–40%。"],
            ["高压酸浸", "250–270°C、5–6 MPa 下硫酸浸出，Ni/Co 转入溶液。"],
            ["中和除杂", "闪蒸降温、逆流洗涤，分段中和沉淀铁、铝等杂质。"],
            ["镍钴沉淀", "加氢氧化钠/氧化镁沉淀镍钴，过滤洗涤干燥得到 MHP。"],
        ],
        "params": [
            ["Ni 回收率", "90–95%"],
            ["Co 回收率", "85–90%"],
            ["温度/压力", "250–270°C / 5–6 MPa"],
            ["主产区", "印尼 HPAL 园区"],
        ],
        "series": [["ni_fut", "沪镍（成本锚）"]],
        "proxy": True,
        "note": "MHP 无公开长周期现货报价；定价多以 LME/沪镍为基准的折扣系数，图表展示沪镍成本锚。",
    },
    {
        "id": "electrolytic",
        "name": "电解镍 / 镍板",
        "alias": "Electrolytic Nickel",
        "stage": 2,
        "icon": "Ni",
        "tag": "湿法电解 / 电积",
        "sub": "Ni 99.9–99.99%｜纯镍",
        "color": "#1E5B54",
        "links": ["stainless", "sulfate", "alloy_end"],
        "processTitle": "精炼与电解工艺",
        "process": [
            ["原料预处理", "硫化镍精矿/高冰镍/镍豆经焙烧、浸出得到硫酸镍溶液。"],
            ["溶液净化", "萃取/化学沉淀除 Fe、Cu、Co、Zn 等杂质，得到纯净电解液。"],
            ["电解精炼", "电解槽中以镍板为阴极、铅银/钛板为阳极，电流效率约 95% 以上，析出电解镍。"],
            ["剪切包装", "剥离、剪切、打包为镍板；可进一步熔铸镍豆/镍块。"],
        ],
        "params": [
            ["品位", "Ni 99.9–99.99%"],
            ["电耗", "约 2,500–3,000 kWh/t"],
            ["主要牌号", "Ni9996 / Ni9999"],
            ["用途", "不锈钢调镍 / 合金 / 电镀"],
        ],
        "series": [
            ["ni_fut", "沪镍主力"],
            ["ni_spot", "现货俄镍"],
        ],
        "note": "沪镍期货覆盖 2020 年以来；现货俄镍来自源表 2019-2022（源表覆盖期有限）。",
    },
    {
        "id": "feni",
        "name": "水淬镍 FENI",
        "alias": "Ferronickel",
        "stage": 2,
        "icon": "FeNi",
        "tag": "电炉冶炼 · 水淬",
        "sub": "15–40% Ni｜特钢 / 不锈钢",
        "color": "#1E5B54",
        "links": ["stainless"],
        "processTitle": "镍铁水淬与精整",
        "process": [
            ["配料电炉冶炼", "红土镍矿/镍铁精矿配还原剂、熔剂，在电炉中还原冶炼。"],
            ["精炼调质", "调整 Ni/Fe 比与杂质含量，得到合格镍铁水。"],
            ["水淬粒化", "铁水冲水急冷成粒，形成水淬镍（FENI）。"],
            ["干燥筛分包装", "去除水分，按粒度分级包装；供不锈钢及特钢企业。"],
        ],
        "params": [
            ["Ni 含量", "15–40%"],
            ["主要进口", "印尼 / 新喀 / 哥伦比亚"],
            ["用途", "不锈钢 / 特钢 / 合金"],
            ["形态", "水淬颗粒"],
        ],
        "series": [["feni", "FENI 到厂价"]],
        "note": "数据库 feni_price 自 2022-08 起记录，月度化展示。",
    },
    {
        "id": "scrap",
        "name": "废不锈钢",
        "alias": "304 Scrap",
        "stage": 3,
        "icon": "Re",
        "tag": "回收 · 分选 · 重熔",
        "sub": "304：Ni 8% / Cr 18%",
        "color": "#3D6E8C",
        "links": ["stainless"],
        "processTitle": "再生不锈钢循环",
        "process": [
            ["回收与拆解", "收集工业边角料、报废家电/厨具/建筑废料，分类拆解。"],
            ["分选与打包", "磁选、光谱/X 射线分选，区分 200/300/400 系，打包压块。"],
            ["重熔精炼", "作为 AOD/电炉原料，与高镍铁、铬铁搭配使用。"],
            ["循环利用", "短流程可显著降低碳排放与能耗，废钢比提升挤压原生镍需求。"],
        ],
        "params": [
            ["304 成分", "Ni 8% / Cr 18%"],
            ["回收率", "95%+"],
            ["经济性", "相对 NPI+铬铁折价明显"],
            ["供应约束", "回收量 / 品质 / 票点"],
        ],
        "series": [["scrap304", "304 废不锈钢"]],
        "override": [9200, "元/吨", "Mysteel 12-24 温州不含税"],
        "note": "源表历史序列覆盖 2019-01 至 2023-02；最新公开报价约 9,200 元/吨（Mysteel 12-24，不含税）。",
    },
    {
        "id": "fecr",
        "name": "高碳铬铁",
        "alias": "High-carbon FeCr",
        "stage": 3,
        "icon": "Cr",
        "tag": "辅料 · 电炉还原",
        "sub": "50% Cr 基｜不锈钢关键辅料",
        "color": "#3D6E8C",
        "links": ["stainless"],
        "aux": True,
        "processTitle": "铬铁冶炼工艺",
        "process": [
            ["铬矿配料", "铬矿（南非/哈萨克/土耳其等）配焦炭、硅石。"],
            ["预热与还原", "回转窑/预热炉处理，电炉 1,600–1,700°C 还原冶炼。"],
            ["渣铁分离", "得到高碳铬铁（Cr 50% 基），浇铸/粒化。"],
            ["进入不锈钢", "与镍铁、废钢一起加入 AOD，提供 18–19% 的铬。"],
        ],
        "params": [
            ["Cr 含量", "50% 基"],
            ["成本占比", "300 系成本约 10%"],
            ["主产区", "内蒙 / 山西 / 四川"],
            ["价格单位", "元/50 基吨"],
        ],
        "series": [["fecr", "高碳铬铁"]],
        "note": "数据库日度数据自 2021-01 起；与铬矿价格共同决定不锈钢成本。",
    },
    {
        "id": "stainless",
        "name": "不锈钢 300/200 系",
        "alias": "Stainless Steel",
        "stage": 3,
        "icon": "SS",
        "tag": "AOD 精炼 · 连铸 · 冷轧",
        "sub": "304/2B 为代表｜Ni 8–8.5%",
        "color": "#3D6E8C",
        "links": ["stainless_end"],
        "processTitle": "从镍铁到 304/2B 冷轧",
        "process": [
            ["电炉/AOD 配料", "高镍铁/低镍铁 + 废不锈钢 + 高碳铬铁 + 少量纯镍/锰，按成分计算配料。"],
            ["AOD 脱碳精炼", "吹氧脱碳、还原、脱硫，控制 C/N 及夹杂物；300 系 Ni 8–8.5%、Cr 18–18.5%。"],
            ["连铸与热轧", "板坯连铸→加热→热轧至 2–5mm 热卷，退火酸洗。"],
            ["冷轧与退火", "冷轧至 0.3–2.0mm，退火酸洗、平整拉矫，得到 2B/冷轧卷板。"],
        ],
        "params": [
            ["300 系成分", "Ni 8–8.5% / Cr 18–18.5%"],
            ["废钢比例", "20–30%+（灵活调整）"],
            ["镍成本占比", "约 60–70%"],
            ["主产区", "福建 / 广西 / 广东 / 无锡 / 佛山"],
        ],
        "series": [
            ["ss_spot", "304/2B 现货"],
            ["ss_fut", "SS 主力连续"],
        ],
        "note": "300 系镍成本以高镍铁/废钢/纯镍配比决定；价格图展示 304/2B 冷轧现货与 SS 期货主力。",
    },
    {
        "id": "sulfate",
        "name": "电池级硫酸镍",
        "alias": "Battery-grade NiSO4",
        "stage": 3,
        "icon": "NiSO₄",
        "tag": "湿法浸出 · 萃取结晶",
        "sub": "Ni ≥ 22.3%｜三元前驱体原料",
        "color": "#3D6E8C",
        "links": ["precursor"],
        "processTitle": "电池级硫酸镍工艺",
        "process": [
            ["原料浸出", "MHP/高冰镍/废镍料/镍豆与硫酸反应，浸出 Ni、Co。"],
            ["净化除杂", "分段沉淀除铁铝、铜、钙镁等杂质。"],
            ["萃取分离", "P204/P507 萃取除杂与镍钴分离，深度净化。"],
            ["蒸发结晶", "浓缩、冷却结晶、离心干燥，产出电池级硫酸镍（Ni ≥ 22.3%）。"],
        ],
        "params": [
            ["Ni 含量", "≥ 22.3%"],
            ["核心杂质", "Fe<10ppm / Cu<5ppm"],
            ["吨耗镍", "约 0.223 吨镍/吨"],
            ["主要原料", "MHP / 高冰镍 / 废镍"],
        ],
        "series": [["ni_fut", "沪镍主力（成本锚）"]],
        "proxy": True,
        "note": "库内暂无电池级硫酸镍长周期公开报价；以沪镍主力作为镍价成本锚，实际报价通常在镍价基础上加硫酸盐溢价。",
    },
    {
        "id": "precursor",
        "name": "三元前驱体",
        "alias": "NCM/NCA Precursor",
        "stage": 3,
        "icon": "NCM",
        "tag": "共沉淀 · 湿法合成",
        "sub": "镍钴锰氢氧化物｜Ni 5/6/8 系",
        "color": "#3D6E8C",
        "links": ["cathode"],
        "processTitle": "共沉淀法制备前驱体",
        "process": [
            ["配液", "硫酸镍、硫酸钴、硫酸锰按 NCM 比例配成混合盐溶液。"],
            ["共沉淀反应", "反应釜中加入氨水络合剂与碱液，N₂ 保护下控制 pH、温度、搅拌转速。"],
            ["陈化与洗涤", "陈化使颗粒长大致密，过滤、洗涤除去硫酸根/钠。"],
            ["干燥与除磁", "干燥、筛分、除磁，得到 D50 约 10–12μm 前驱体。"],
        ],
        "params": [
            ["常见比例", "NCM523 / 622 / 811"],
            ["D50 粒径", "10–12 μm"],
            ["关键控制", "pH / 氨浓度 / 搅拌 / 温度"],
            ["直接成本", "硫酸镍占前驱体成本 60%+"],
        ],
        "series": [["ni_fut", "沪镍主力（成本锚）"]],
        "proxy": True,
        "note": "库内暂无前驱体公开长周期价格；以沪镍作为原料成本锚，实际价格还受钴锰、加工费与供需影响。",
    },
    {
        "id": "cathode",
        "name": "三元正极材料",
        "alias": "NCM/NCA Cathode",
        "stage": 3,
        "icon": "NCM",
        "tag": "高温烧结 · 包覆",
        "sub": "高镍三元｜动力电池核心",
        "color": "#3D6E8C",
        "links": ["battery_end"],
        "processTitle": "正极材料烧结工艺",
        "process": [
            ["混合", "前驱体与氢氧化锂/碳酸锂按化学计量比混合均匀。"],
            ["高温烧结", "氧气气氛下 750–900°C 烧结，形成层状三元材料。"],
            ["破碎分级", "破碎、分级、包覆/掺杂，改善循环与安全性。"],
            ["筛分除磁包装", "控制残碱、磁性异物与粒度，成品包装。"],
        ],
        "params": [
            ["镍含量", "5 系 / 6 系 / 8 系 / 9 系"],
            ["烧结温度", "750–900°C"],
            ["关键指标", "克容量 / 首效 / 残碱"],
            ["成本构成", "镍钴原料占 70%+"],
        ],
        "series": [["ni_fut", "沪镍主力（成本锚）"]],
        "proxy": True,
        "note": "库内暂无三元正极材料长周期公开价格；以沪镍作为镍原料成本锚，实际价格受锂价、加工费与高镍溢价影响。",
    },
    {
        "id": "stainless_end",
        "name": "不锈钢终端",
        "alias": "Stainless Steel Demand",
        "stage": 4,
        "icon": "SS",
        "tag": "建筑 / 家电 / 机械 / 交通",
        "sub": "300 系产量占比约 50%+",
        "color": "#6B7A3A",
        "links": [],
        "processTitle": "终端需求与传导",
        "process": [
            ["建筑装饰", "管材、板材、幕墙、电梯装饰等，受地产竣工与基建影响。"],
            ["家电与日用品", "冷轧 304/2B 用于厨具、家电面板、水槽等，受消费与出口影响。"],
            ["机械与化工", "耐蚀设备、压力容器、能源与化工管道，需求相对刚性。"],
            ["交通与轻量化", "轨交、汽车排气/结构件；新能源车渗透带动高端不锈钢需求。"],
        ],
        "params": [
            ["需求占比", "建筑装饰 / 家电 / 机械为主"],
            ["300 系占比", "约 50%+（月度波动）"],
            ["出口", "11 月出口 45.03 万吨，同比 +11.1%"],
            ["核心指标", "社会库存 / 厂库 / 排产"],
        ],
        "series": [["ss300_out", "300系月度产量"]],
        "demand": True,
        "note": "需求端跟踪指标：300 系不锈钢月度产量（万吨）；库存与出口数据见系统基本面模块。",
    },
    {
        "id": "battery_end",
        "name": "动力电池 / 储能 / 3C",
        "alias": "EV / ESS / Consumer",
        "stage": 4,
        "icon": "Li",
        "tag": "新能源车 · 储能 · 消费电子",
        "sub": "高镍三元 vs 磷酸铁锂",
        "color": "#6B7A3A",
        "links": [],
        "processTitle": "终端需求与传导",
        "process": [
            ["新能源车", "高镍三元（NCM811/NCA）用于中高端长续航车型；磷酸铁锂主导中低续航与储能。"],
            ["储能", "以磷酸铁锂为主，三元占比较小但对高镍材料仍有边际需求。"],
            ["消费电子", "钴酸锂/三元用于手机、笔记本、可穿戴，需求相对稳定。"],
            ["技术趋势", "高镍化提高镍需求强度，但成本、安全与材料路线竞争影响需求弹性。"],
        ],
        "params": [
            ["主要路线", "三元 / 磷酸铁锂 / 钴酸锂"],
            ["镍需求", "高镍化提升单耗"],
            ["需求驱动", "新能源车渗透率 / 储能装机"],
            ["成本锚", "沪镍 / LME 镍"],
        ],
        "series": [["ni_fut", "沪镍主力（成本锚）"]],
        "proxy": True,
        "note": "库内暂无新能源终端销量长周期数据；展示沪镍价格作为电池镍成本参照。",
    },
    {
        "id": "alloy_end",
        "name": "合金 / 电镀 / 其他",
        "alias": "Alloy / Plating / Others",
        "stage": 4,
        "icon": "Ni",
        "tag": "高温合金 · 耐蚀合金 · 电镀",
        "sub": "航空航天 / 化工 / 电镀",
        "color": "#6B7A3A",
        "links": [],
        "processTitle": "终端需求与传导",
        "process": [
            ["高温合金", "广泛应用于航空发动机、燃气轮机、核电设备，是镍最高端需求。"],
            ["耐蚀合金", "化工、海洋工程、油气管道等极端腐蚀环境。"],
            ["电镀与表面处理", "镍电镀用于汽车、五金、电子元器件，需求相对稳定。"],
            ["硬质合金 / 催化", "镍作为粘结剂或催化剂，需求体量较小但附加值高。"],
        ],
        "params": [
            ["高温合金占比", "约 10% 左右"],
            ["电镀占比", "约 5–8%"],
            ["需求特征", "高端化、附加值高"],
            ["成本锚", "沪镍 / LME 镍"],
        ],
        "series": [["ni_fut", "沪镍主力（成本锚）"]],
        "proxy": True,
        "note": "细分终端暂无公开长周期价格；展示沪镍主力作为纯镍成本锚。",
    },
]

LINKS = [
    ("laterite", "npi", "红土镍矿 → 高镍铁", "solid"),
    ("laterite", "low_npi", "低品位矿 → 低镍铁", "solid"),
    ("laterite", "high_ice", "红土镍矿 → 高冰镍", "solid"),
    ("laterite", "mhp", "红土镍矿 → MHP", "solid"),
    ("sulfide", "high_ice", "硫化矿精矿 → 高冰镍", "solid"),
    ("sulfide", "electrolytic", "硫化矿 → 电解镍", "solid"),
    ("npi", "stainless", "高镍铁 → 300系不锈钢", "main"),
    ("low_npi", "stainless", "低镍铁 → 200系不锈钢", "solid"),
    ("scrap", "stainless", "废不锈钢 → AOD", "solid"),
    ("fecr", "stainless", "铬铁 → 不锈钢", "aux"),
    ("electrolytic", "stainless", "纯镍调镍 → 不锈钢", "solid"),
    ("electrolytic", "sulfate", "纯镍/镍豆 → 硫酸镍", "solid"),
    ("electrolytic", "alloy_end", "纯镍 → 合金/电镀", "solid"),
    ("feni", "stainless", "水淬镍 → 不锈钢/特钢", "solid"),
    ("high_ice", "sulfate", "高冰镍 → 硫酸镍", "main"),
    ("high_ice", "electrolytic", "高冰镍 → 电解镍", "solid"),
    ("mhp", "sulfate", "MHP → 硫酸镍", "main"),
    ("sulfate", "precursor", "硫酸镍 → 三元前驱体", "main"),
    ("precursor", "cathode", "前驱体 → 三元正极", "main"),
    ("cathode", "battery_end", "正极 → 动力电池/储能", "main"),
    ("stainless", "stainless_end", "不锈钢 → 终端需求", "main"),
]


def main():
    series = build_series()
    data = {
        "series": series,
        "nodes": NODES,
        "links": LINKS,
        "meta": {
            "title": "镍全产业链图谱",
            "subtitle": "从镍矿到终端需求 · 点击任一产品查看生产工艺与历史价格",
            "updated": "2026-12-28",
            "sources": "用户《镍系源数据-24.07.31.xlsx》、数据库日度/月度序列、新浪财经 akshare、SMM / Mysteel / 卓创公开信息",
        },
    }
    echarts = (ROOT / "assets/echarts.min.js").read_text(encoding="utf-8")
    index = (ROOT / "src/web_chain/index.html").read_text(encoding="utf-8")
    css = (ROOT / "src/web_chain/style.css").read_text(encoding="utf-8")
    js = (ROOT / "src/web_chain/app.js").read_text(encoding="utf-8")
    html = (
        index.replace("/*__CSS__*/", css)
        .replace("/*__DATA__*/", "window.CHAIN_DATA = " + json.dumps(data, ensure_ascii=False) + ";")
        .replace("/*__ECHARTS__*/", echarts)
        .replace("/*__APP__*/", js)
    )
    target = OUT / "nickel_chain.html"
    target.write_text(html, encoding="utf-8")
    if db.enabled():
        db.write_document("nickel_chain", data)
        print("[db] 已同步 nickel_chain 到 PostgreSQL")
    print("written", target, round(target.stat().st_size / 1024), "KB")
    print("series:", ", ".join(f"{k}:{len(v['points'])}" for k, v in series.items()))


if __name__ == "__main__":
    main()
