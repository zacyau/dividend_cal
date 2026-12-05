"""所有 baostock 查询操作。只能在 BaostockClient 的工作线程内执行。"""

from __future__ import annotations

from datetime import datetime, timedelta

import baostock as bs
import pandas as pd

from . import bs_patch


class BsQueryError(Exception):
    """baostock 返回错误码或连接中断。"""


def convert_stock_code(code: str) -> str:
    """简写代码转 baostock 格式：6 开头沪市 sh，其余深市 sz。"""
    return f"sh.{code}" if code.startswith("6") else f"sz.{code}"


def _collect(rs, what: str) -> pd.DataFrame:
    """完整遍历 ResultData；连接中断时抛错而不是返回半截数据。"""
    if rs.error_code != "0":
        raise BsQueryError(f"{what} 查询失败: {rs.error_msg}")
    rows = []
    while rs.error_code == "0" and rs.next():
        rows.append(rs.get_row_data())
    if rs.error_code != "0":
        raise BsQueryError(f"{what} 翻页失败: {rs.error_msg}")
    # next() 在收发失败时会静默返回 False，这里用 socket 状态把这种"半截数据"识别出来
    if not bs_patch.socket_alive(bs_patch.current_socket()):
        raise BsQueryError(f"{what} 查询中连接中断")
    return pd.DataFrame(rows, columns=rs.fields) if rows else pd.DataFrame(columns=rs.fields)


def fetch_stock_list() -> pd.DataFrame:
    """沪深 A 股列表，尝试最近 7 天找到有数据的交易日。"""
    today = datetime.now()
    for i in range(7):
        day = (today - timedelta(days=i)).strftime("%Y-%m-%d")
        rs = bs.query_all_stock(day=day)
        if rs.error_code != "0":
            continue
        df = _collect(rs, "股票列表")
        df = df[df["code"].str.startswith(("sh.6", "sz.0", "sz.3"))]
        if df.empty:
            continue
        df = df.copy()
        df["代码"] = df["code"].str.replace("sh.", "", regex=False).str.replace("sz.", "", regex=False)
        df["名称"] = df["code_name"]
        return df[["code", "代码", "名称"]].reset_index(drop=True)
    raise BsQueryError("最近 7 个交易日均无法获取股票列表")


def fetch_dividend_years(bs_code: str, years: list[int]) -> dict[int, pd.DataFrame]:
    """按财报年度查询分红，返回 {year: DataFrame}。"""
    out: dict[int, pd.DataFrame] = {}
    for year in years:
        rs = bs.query_dividend_data(code=bs_code, year=str(year), yearType="report")
        out[int(year)] = _collect(rs, f"{bs_code} {year} 年分红")
    return out


def fetch_price_history(bs_code: str, start_year: int) -> pd.DataFrame:
    """不复权日线（买入价与再投入价都用原始价格）。"""
    rs = bs.query_history_k_data_plus(
        code=bs_code,
        fields="date,code,open,high,low,close,volume",
        start_date=f"{start_year}-01-01",
        end_date=datetime.now().strftime("%Y-%m-%d"),
        frequency="d",
        adjustflag="3",
    )
    df = _collect(rs, f"{bs_code} 日线")
    if df.empty:
        return df
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    return df
