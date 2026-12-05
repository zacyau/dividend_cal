"""数据服务：把"缓存"和"baostock 访问"组合成业务需要的三个数据集。"""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from .baostock_client import BaostockClient, DataSourceError
from . import bs_ops, dividend
from .cache import TTLCache


class DataService:
    def __init__(self, client: BaostockClient, *, stock_list_ttl=6 * 3600, dividend_ttl=24 * 3600,
                 price_ttl=6 * 3600, result_ttl=3600, min_buy_year=1990):
        self.client = client
        self.min_buy_year = min_buy_year
        self._stock_list = TTLCache(stock_list_ttl)
        self._dividends = TTLCache(dividend_ttl, maxsize=20000)
        self._prices = TTLCache(price_ttl, maxsize=1000)
        self._results = TTLCache(result_ttl, maxsize=2000)

    # ---------- 股票列表 ----------

    def get_stock_list(self) -> pd.DataFrame:
        return self._stock_list.get_or_load("all", lambda: self.client.submit(bs_ops.fetch_stock_list))

    def search_stock(self, keyword: str, limit: int = 20) -> list[dict]:
        df = self.get_stock_list()
        if df.empty:
            return []
        kw = keyword.strip()
        if kw:
            df = df[
                df["代码"].str.contains(kw, case=False, na=False, regex=False)
                | df["名称"].str.contains(kw, case=False, na=False, regex=False)
            ]
        return df[["代码", "名称"]].head(limit).to_dict("records")

    def get_stock_info(self, stock_code: str) -> dict | None:
        df = self.get_stock_list()
        row = df[df["代码"] == stock_code]
        if row.empty:
            return None
        return {"code": row.iloc[0]["代码"], "name": row.iloc[0]["名称"]}

    # ---------- 分红 / 行情 ----------

    def get_dividend_history(self, stock_code: str, start_year: int) -> pd.DataFrame:
        """按年缓存：只向 baostock 查缺失的年份。"""
        bs_code = bs_ops.convert_stock_code(stock_code)
        # 多取一个财报年度：年末公告、次年年初除息的分红归属上一年财报，
        # 若只从买入年份开始查，年初买入会漏掉这笔已到账的现金分红。
        first_year = max(self.min_buy_year, start_year - 1)
        years = list(range(first_year, datetime.now().year + 1))
        missing = [y for y in years if not self._dividends.has(("year", bs_code, y))]
        if missing:
            fetched = self.client.submit(bs_ops.fetch_dividend_years, bs_code, missing)
            for year, frame in fetched.items():
                self._dividends.set(("year", bs_code, year), frame)
        frames = [self._dividends.get(("year", bs_code, y)) for y in years]
        frames = [f for f in frames if f is not None and not f.empty]
        if not frames:
            return pd.DataFrame()
        return pd.concat(frames, ignore_index=True)

    def get_price_history(self, stock_code: str, start_year: int) -> pd.DataFrame:
        bs_code = bs_ops.convert_stock_code(stock_code)
        full = self._prices.get_or_load(
            ("full", bs_code), lambda: self.client.submit(bs_ops.fetch_price_history, bs_code, self.min_buy_year)
        )
        if full is None or full.empty:
            return pd.DataFrame()
        # 与原逻辑一致：只用买入年份 1 月 1 日及之后的行情
        return full[full["date"] >= pd.Timestamp(f"{start_year}-01-01")].reset_index(drop=True)

    # ---------- 计算 ----------

    def calculate(self, stock_code: str, buy_year: int, buy_price: float | None, buy_shares: int) -> dict:
        key = (stock_code, buy_year, buy_price, buy_shares)
        result = self._results.get(key)
        if result is not None and "error" not in result:
            return result
        result = self._calculate_uncached(stock_code, buy_year, buy_price, buy_shares)
        if "error" not in result:
            self._results.set(key, result)
        return result

    def _calculate_uncached(self, stock_code, buy_year, buy_price, buy_shares) -> dict:
        dividend_df = self.get_dividend_history(stock_code, buy_year)
        if dividend_df.empty:
            return {"error": "未查询到分红数据（该股票可能在此期间没有分红）"}
        price_df = self.get_price_history(stock_code, buy_year)
        return dividend.calculate(stock_code, buy_year, buy_price, buy_shares, dividend_df, price_df)

    # ---------- 预热 / 状态 ----------

    def warmup(self) -> None:
        """启动后异步拉一次股票列表，让首次搜索不用等网络。"""
        if not self._stock_list.has("all"):
            self.client.submit_async(bs_ops.fetch_stock_list)

    def stats(self) -> dict:
        return {
            "stock_list": self._stock_list.stats(),
            "dividends": self._dividends.stats(),
            "prices": self._prices.stats(),
            "results": self._results.stats(),
        }


__all__ = ["DataService", "DataSourceError"]
