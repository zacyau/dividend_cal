"""锁定回本计算口径（与原 backend/app.py 一致）。"""

import pandas as pd
import pytest

from app.services import dividend


def div_df(rows):
    """rows: (除权除息日, 每股现金, 每股送股, 每股转增)"""
    return pd.DataFrame(
        [
            {
                "dividOperateDate": d,
                "dividPlanDate": d,
                "dividCashPsBeforeTax": c,
                "dividStocksPs": s,
                "dividReserveToStockPs": r,
            }
            for d, c, s, r in rows
        ]
    )


def price_df(prices):
    return pd.DataFrame(
        {"date": pd.to_datetime([d for d, _ in prices]), "close": [float(c) for _, c in prices]}
    )


FLAT_10 = [(f"2015-01-{d:02d}", 10.0) for d in range(1, 29)] + [(f"2016-01-{d:02d}", 10.0) for d in range(1, 29)]


def test_simple_payback():
    rows = [(f"{y}-06-01", 1.0, 0, 0) for y in range(2015, 2025)]
    res = dividend.calculate("600000", 2015, 10.0, 1000, div_df(rows), price_df(FLAT_10))
    assert "error" not in res
    assert res["total_cost"] == 10000.0
    w = res["without_reinvest"]
    assert w["total_dividend"] == 10000.0
    assert w["payback_ratio"] == 100.0
    assert w["years_to_payback"] == 9
    assert w["final_shares"] == 1000
    assert [d["year"] for d in res["dividends"]] == list(range(2015, 2025))


def test_payback_in_same_year_is_zero_not_none():
    rows = [("2015-06-01", 20.0, 0, 0)]
    res = dividend.calculate("600000", 2015, 10.0, 1000, div_df(rows), price_df(FLAT_10))
    assert res["without_reinvest"]["years_to_payback"] == 0


def test_not_paid_back_returns_none():
    rows = [("2015-06-01", 0.5, 0, 0)]
    res = dividend.calculate("600000", 2015, 10.0, 1000, div_df(rows), price_df(FLAT_10))
    assert res["without_reinvest"]["years_to_payback"] is None
    assert res["without_reinvest"]["payback_ratio"] == 5.0


def test_dividends_before_buy_year_are_excluded():
    rows = [("2014-06-01", 5.0, 0, 0)]
    res = dividend.calculate("600000", 2015, 10.0, 1000, div_df(rows), price_df(FLAT_10))
    assert res == {"error": "该股票在指定年份后没有分红记录"}


def test_duplicate_rows_from_baostock_are_ignored():
    # baostock 会把同一条分红记录重复返回多次（2025/2026 年银行股实测 8~9 次）
    rows = [("2025-07-11", 2.0, 0, 0)]
    rows += [("2026-01-16", 1.013, 0, 0)] * 8
    rows += [("2026-07-10", 1.003, 0, 0)] * 8
    parsed = dividend.parse_dividends(div_df(rows), 2020)
    assert [(d["year"], d["cash_dividend"]) for d in parsed] == [
        (2025, 2.0), (2026, 2.016)
    ]


def test_plan_date_is_used_as_fallback():
    df = pd.DataFrame(
        [{"dividOperateDate": "", "dividPlanDate": "2015-05-01", "dividCashPsBeforeTax": 1.0,
          "dividStocksPs": "", "dividReserveToStockPs": ""}]
    )
    assert dividend.parse_dividends(df, 2015) == [
        {"year": 2015, "cash_dividend": 1.0, "stock_dividend": 0.0, "stock_transfer": 0.0, "date": ""}
    ]


def test_bonus_and_transfer_increase_shares_without_cash():
    rows = [("2015-06-01", 0, 0.2, 0.1)]
    res = dividend.calculate("600000", 2015, 10.0, 1000, div_df(rows), price_df(FLAT_10))
    w = res["without_reinvest"]
    assert w["total_dividend"] == 0.0
    assert w["final_shares"] == 1300
    assert w["yearly_data"][0]["new_shares_from_bonus"] == 200
    assert w["yearly_data"][0]["new_shares_from_transfer"] == 100
    assert w["yearly_data"][0]["shares_before"] == 1000


def test_cash_after_bonus_uses_new_share_count():
    rows = [("2015-06-01", 1.0, 0, 0), ("2016-06-01", 1.0, 1.0, 0), ("2017-06-01", 1.0, 0, 0)]
    res = dividend.calculate("600000", 2015, 10.0, 1000, div_df(rows), price_df(FLAT_10))
    w = res["without_reinvest"]
    # 2016 年分红按送股前的 1000 股计算，2017 年按送股后的 2000 股计算
    assert [d["yearly_cash_dividend"] for d in w["yearly_data"]] == [1000.0, 1000.0, 2000.0]
    assert w["total_dividend"] == 4000.0
    assert w["final_shares"] == 2000


def test_multiple_dividends_in_one_year_are_merged():
    rows = [("2015-06-01", 0.5, 0, 0), ("2015-09-01", 0.5, 0, 0)]
    res = dividend.calculate("600000", 2015, 10.0, 1000, div_df(rows), price_df(FLAT_10))
    assert len(res["dividends"]) == 1
    assert res["dividends"][0]["cash_dividend"] == 1.0
    assert res["without_reinvest"]["total_dividend"] == 1000.0


def test_fractional_shares_are_converted_to_cash():
    # 250 股 10 送 1 → 25 股；用 1050 股 10 送 0.15 → 157.5 股，零股 0.5 折 0.5 元
    rows = [("2015-06-01", 0, 0.15, 0)]
    res = dividend.calculate("600000", 2015, 10.0, 1050, div_df(rows), price_df(FLAT_10))
    w = res["without_reinvest"]
    assert w["final_shares"] == 1207
    assert w["total_dividend"] == 0.5


@pytest.mark.parametrize(
    "prices, buy_year, expected",
    [
        ([("2015-01-05", 12.0), ("2015-01-06", 13.0)], 2015, 12.0),  # 当年首个交易日收盘价
        ([("2015-01-05", 12.0), ("2015-01-06", 13.0)], 2014, 12.0),  # 当年无数据时取最早价格
    ],
)
def test_default_buy_price(prices, buy_year, expected):
    rows = [(f"{buy_year}-06-01", 1.0, 0, 0)]
    res = dividend.calculate("600000", buy_year, None, 100, div_df(rows), price_df(prices))
    assert res["buy_price"] == expected


@pytest.mark.parametrize("price", [0.0, -1.0, float("nan")])
def test_invalid_explicit_price(price):
    rows = [("2015-06-01", 1.0, 0, 0)]
    assert dividend.calculate("600000", 2015, price, 100, div_df(rows), price_df(FLAT_10)) == {
        "error": "买入价格必须大于0"
    }


def test_invalid_fetched_price():
    rows = [("2015-06-01", 1.0, 0, 0)]
    res = dividend.calculate("600000", 2015, None, 100, div_df(rows), price_df([("2015-01-05", 0.0)]))
    assert res == {"error": "获取的股价无效（≤0），请手动输入买入价格"}


def test_missing_data_errors():
    rows = [("2015-06-01", 1.0, 0, 0)]
    assert "error" in dividend.calculate("600000", 2015, 10, 100, pd.DataFrame(), price_df(FLAT_10))
    assert "error" in dividend.calculate("600000", 2015, 10, 100, div_df(rows), pd.DataFrame())


def test_reinvest_buys_lots_of_100_and_keeps_remainder():
    rows = [("2015-07-01", 2.5, 0, 0), ("2016-07-01", 1.0, 0, 0)]
    prices = FLAT_10 + [(f"2017-01-{d:02d}", 10.0) for d in range(1, 29)]
    res = dividend.calculate("600000", 2015, 10.0, 1000, div_df(rows), price_df(prices))
    r = res["with_reinvest"]
    # 2015：2500 元按 10 元买 200 股，剩 500；2016：1200+500=1700 元买 100 股，剩 700
    assert r["final_shares"] == 1300
    assert r["total_reinvested"] == 3000.0
    assert r["remaining_cash"] == 700.0
    assert r["total_dividend"] == 3700.0
    assert r["yearly_data"][0]["new_shares_from_reinvest"] == 200
    assert r["yearly_data"][1]["shares_before_dividend"] == 1200
    assert r["yearly_data"][1]["shares_after"] == 1300
    assert r["years_to_payback"] is None


def test_each_dividend_uses_its_own_ex_date_price():
    # 同一年两笔分红：1 月除息日股价 20，7 月除息日股价 5
    rows = [("2015-01-20", 2.0, 0, 0), ("2015-07-20", 2.0, 0, 0)]
    prices = [("2015-01-05", 10.0), ("2015-01-20", 20.0), ("2015-07-20", 5.0)]
    res = dividend.calculate("600036", 2015, None, 1000, div_df(rows), price_df(prices))
    r = res["with_reinvest"]
    # 第一笔 2000 元 @20 买 100 股；第二笔 2200 元 @5 买 400 股（旧逻辑会按 20 元只买 200 股）
    assert r["final_shares"] == 1500
    assert r["total_reinvested"] == 4000.0
    assert r["remaining_cash"] == 200.0
    assert r["total_dividend"] == 4200.0
    row = r["yearly_data"][0]
    assert row["cash_per_share"] == 4.0
    assert row["shares_before_dividend"] == 1000
    assert row["new_shares_from_reinvest"] == 500
    assert row["shares_after"] == 1500
    assert row["cash_balance"] == 200.0


def test_reinvest_price_uses_ex_date_close():
    rows = [("2015-07-01", 2.5, 0, 0)]
    prices = [(d, c) for d, c in FLAT_10 if d.startswith("2015")] + [("2015-07-01", 20.0)]
    res = dividend.calculate("600000", 2015, 10.0, 1000, div_df(rows), price_df(prices))
    r = res["with_reinvest"]
    assert r["final_shares"] == 1100
    assert r["remaining_cash"] == 500.0


def test_reinvest_skips_when_below_one_lot():
    rows = [("2015-07-01", 0.5, 0, 0)]
    res = dividend.calculate("600000", 2015, 10.0, 1000, div_df(rows), price_df(FLAT_10))
    r = res["with_reinvest"]
    assert r["final_shares"] == 1000
    assert r["remaining_cash"] == 500.0
    assert r["total_reinvested"] == 0.0


def test_reinvested_cash_still_counts_toward_payback():
    # 口径说明：已用于买入股票的现金仍计入回本
    rows = [("2015-07-01", 10.0, 0, 0)]
    res = dividend.calculate("600000", 2015, 10.0, 100, div_df(rows), price_df(FLAT_10))
    r = res["with_reinvest"]
    assert r["years_to_payback"] == 0
    assert r["total_dividend"] == 1000.0
    assert r["total_reinvested"] == 1000.0
    assert r["remaining_cash"] == 0.0
    assert r["final_shares"] == 200


def test_reinvest_falls_back_to_year_average_price():
    rows = [("2015-07-01", 2.5, 0, 0)]
    prices = [("2015-01-05", 10.0), ("2015-06-28", 20.0)]  # 行情在除息日之前结束
    res = dividend.calculate("600000", 2015, 10.0, 1000, div_df(rows), price_df(prices))
    r = res["with_reinvest"]
    # 均价 15 元：2500 / 15 = 166 股 → 100 股，花 1500，剩 1000
    assert r["final_shares"] == 1100
    assert r["remaining_cash"] == 1000.0


def test_results_are_json_native():
    import json

    rows = [("2015-07-01", 2.5, 0.1, 0), ("2016-07-01", 1.0, 0, 0)]
    res = dividend.calculate("600000", 2015, 10.0, 1000, div_df(rows), price_df(FLAT_10))
    json.dumps(res)
