"""
用本地假数据源启动服务（无网络 / 前端开发 / 演示时使用）：
    python scripts/dev_fake.py            # http://127.0.0.1:8001

数据按真实线协议由 tests/fake_bs_server.py 提供，仅包含 600000（浦发银行）等几只股票。
"""

from __future__ import annotations

import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests import fake_bs_server as fake  # noqa: E402

CASH = {2015: 0.8, 2016: 0.9, 2017: 1.0, 2018: 1.2, 2019: 1.3, 2020: 1.4, 2021: 1.5, 2022: 1.6, 2023: 1.7, 2024: 1.8, 2025: 1.9}


def dividend_rows(code: str, year: int):
    if code != "sh.600000" or year not in CASH:
        return []
    bonus = "0.2" if year == 2018 else "0"  # 10 送 2
    transfer = "0.3" if year == 2021 else "0"  # 转增 3
    return [[code, f"{year}-04-01", f"{year}-07-01", str(CASH[year]), bonus, transfer]]


def price_rows(code: str):
    rows = []
    for year in range(2015, 2027):
        close = round(10 * math.pow(1.12, year - 2015), 2)
        rows.append([f"{year}-01-05", code, str(close), str(close), str(close), str(close), "1000"])
        rows.append([f"{year}-07-01", code, str(close), str(close), str(close), str(close), "1000"])
    return rows


fake._dividend_rows = dividend_rows
fake._price_rows = price_rows

server = fake.FakeBsServer()
server.start()
os.environ["DIVIDEND_BS_HOST"] = "127.0.0.1"
os.environ["DIVIDEND_BS_PORT"] = str(server.port)
os.environ.setdefault("DIVIDEND_IDLE_RELOGIN", "0")

import uvicorn  # noqa: E402

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=int(os.environ.get("PORT", "8001")), log_level="info")
