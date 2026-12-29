"""铬镍不锈钢交易策略系统 · 一键入口。

用法：
  python main.py            使用本地缓存重建策略与看板
  python main.py --update   重新抓取期货行情、解析 Excel 后重建
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"


def run(script: str, *args: str) -> None:
    cmd = [sys.executable, str(SRC / script), *args]
    print(f"\n>>> {' '.join(cmd)}")
    subprocess.run(cmd, check=True, cwd=ROOT)


def main() -> None:
    parser = argparse.ArgumentParser(description="铬镍不锈钢交易策略系统")
    parser.add_argument("--update", action="store_true", help="重新抓取期货行情并解析 Excel")
    args = parser.parse_args()

    if args.update:
        run("fetch_futures.py", "--refresh")
        run("extract_fundamentals.py")
    else:
        # 缓存缺失时自动补抓/解析
        if not (ROOT / "data" / "futures_contracts.csv").exists():
            run("fetch_futures.py")
        if not (ROOT / "data" / "latest_snapshot.json").exists():
            run("extract_fundamentals.py")

    run("strategy_engine.py")
    run("build_dashboard.py")
    print(f"\n完成。打开看板: {ROOT / 'output' / 'dashboard.html'}")


if __name__ == "__main__":
    main()
