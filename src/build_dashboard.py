"""把策略结果、ECharts 与前端代码打包为离线可打开的单文件看板。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "web"
OUT = ROOT / "output" / "dashboard.html"
ASSETS = ROOT / "assets"


def main() -> None:
    data_path = ROOT / "output" / "strategy_data.json"
    data_text = data_path.read_text(encoding="utf-8")
    # 防止 JSON 中出现 </script> 截断脚本标签
    data_text = data_text.replace("</", "<\\/")

    css = (WEB / "style.css").read_text(encoding="utf-8")
    html = (WEB / "index.html").read_text(encoding="utf-8")
    echarts_js = (ASSETS / "echarts.min.js").read_text(encoding="utf-8")
    js_files = ["app_core.js", "app_outright.js", "app_calendar.js", "app_cross.js", "app_fund.js", "app_rawmix.js", "app_main.js"]
    app_js = "\n".join((WEB / f).read_text(encoding="utf-8") for f in js_files)

    html = html.replace("/*__CSS__*/", css)
    html = html.replace("__DATA__", data_text)
    html = html.replace("/*__ECHARTS__*/", echarts_js)
    html = html.replace("/*__APP_JS__*/", app_js)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    print(f"已生成看板: {OUT} ({OUT.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()
