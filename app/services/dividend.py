"""
分红回本计算（纯函数，不碰网络）。

口径与原 backend/app.py 完全一致，这里只是把"取数"和"计算"拆开，方便单元测试：
- 回本判定：累计现金分红 >= 买入总成本（再投入模式下已用于买入股票的现金仍计入）
- 送股 / 转增按整数股增加持股，零股按 1 元/股折算为现金
- 再投入按 A 股规则以 100 股整数倍买入，价格优先取除权除息日当天收盘价，否则取当年均价
"""

from __future__ import annotations

import math

import pandas as pd


def parse_dividend_events(dividend_df: pd.DataFrame, buy_year: int) -> list[dict]:
    """解析并去重每一笔分红事件（不按年合并），按除息日期排序。"""
    events = []
    seen = set()
    for _, row in dividend_df.iterrows():
        # baostock 对部分股票（如 2025/2026 年的银行股）会把同一条分红记录重复返回 8~9 次，
        # 全字段相同。必须先去重，否则按年求和会把每股分红放大好几倍。
        key = (
            str(row.get("dividOperateDate", "")),
            str(row.get("dividPlanDate", "")),
            str(row.get("dividCashPsBeforeTax", "")),
            str(row.get("dividStocksPs", "")),
            str(row.get("dividReserveToStockPs", "")),
        )
        if key in seen:
            continue
        seen.add(key)
        try:
            # 优先从除权除息日提取年份，回退到预案公告日
            oper_date = str(row.get("dividOperateDate", ""))
            if oper_date and len(oper_date) >= 4:
                divid_year = int(oper_date[:4])
            else:
                plan_date = str(row.get("dividPlanDate", ""))
                if plan_date and len(plan_date) >= 4:
                    divid_year = int(plan_date[:4])
                else:
                    continue

            if divid_year >= buy_year:
                cash_ps = row.get("dividCashPsBeforeTax", 0)
                cash_div = float(cash_ps) if pd.notna(cash_ps) and cash_ps != "" else 0

                stock_ps = row.get("dividStocksPs", 0)
                stock_div = float(stock_ps) if pd.notna(stock_ps) and stock_ps != "" else 0

                reserve_ps = row.get("dividReserveToStockPs", "")
                stock_transfer = float(reserve_ps) if pd.notna(reserve_ps) and reserve_ps != "" else 0

                cash_dividend = cash_div if cash_div > 0 else 0
                stock_dividend = stock_div if stock_div > 0 else 0
                stock_transfer = stock_transfer if stock_transfer > 0 else 0

                if cash_dividend > 0 or stock_dividend > 0 or stock_transfer > 0:
                    events.append(
                        {
                            "year": divid_year,
                            "cash_dividend": cash_dividend,
                            "stock_dividend": stock_dividend,
                            "stock_transfer": stock_transfer,
                            "date": oper_date,
                        }
                    )
        except Exception:
            continue

    # 同一天可能有多笔不同类型分红；按日期稳定排序，保证再投入按时间顺序执行
    events.sort(key=lambda x: x["date"] or f"{x['year']}-00-00")
    return events


def parse_dividends(dividend_df: pd.DataFrame, buy_year: int) -> list[dict]:
    """把分红事件按年合并（用于展示和不再投入策略）。"""
    dividends = parse_dividend_events(dividend_df, buy_year)

    merged: dict[int, dict] = {}
    for div in dividends:
        year = div["year"]
        if year not in merged:
            merged[year] = {
                "year": year,
                "cash_dividend": 0,
                "stock_dividend": 0,
                "stock_transfer": 0,
                "date": div["date"],
            }
        merged[year]["cash_dividend"] += div["cash_dividend"]
        merged[year]["stock_dividend"] += div["stock_dividend"]
        merged[year]["stock_transfer"] += div["stock_transfer"]

    out = list(merged.values())
    out.sort(key=lambda x: x["year"])
    return out


def calculate_without_reinvest(dividends, buy_price, buy_shares, total_cost, buy_year):
    """策略一：现金分红不再投入。送股和转增增加持股数但不计入回本金额。"""
    total_cash_dividend = 0
    current_shares = float(buy_shares)
    years_to_payback = None
    yearly_data = []

    for div in dividends:
        cash_dividend = div["cash_dividend"] * current_shares

        total_bonus_shares = current_shares * div["stock_dividend"]
        stock_bonus = int(total_bonus_shares)
        fractional_bonus = total_bonus_shares - stock_bonus

        total_transfer_shares = current_shares * div["stock_transfer"]
        stock_transfer = int(total_transfer_shares)
        fractional_transfer = total_transfer_shares - stock_transfer

        # 零股按面值 1 元/股折算为现金补偿
        fractional_cash = (fractional_bonus + fractional_transfer) * 1.0
        cash_dividend += fractional_cash
        total_cash_dividend += cash_dividend

        yearly_data.append(
            {
                "year": div["year"],
                "cash_per_share": div["cash_dividend"],
                "stock_bonus_per_share": div["stock_dividend"],
                "stock_transfer_per_share": div["stock_transfer"],
                "yearly_cash_dividend": round(cash_dividend, 2),
                "total_cash_dividend": round(total_cash_dividend, 2),
                "shares_before": int(current_shares),
                "new_shares_from_bonus": stock_bonus,
                "new_shares_from_transfer": stock_transfer,
                "shares_after": int(current_shares + stock_bonus + stock_transfer),
                "payback_ratio": round(total_cash_dividend / total_cost * 100, 2),
            }
        )

        current_shares += stock_bonus + stock_transfer

        if years_to_payback is None and total_cash_dividend >= total_cost:
            years_to_payback = div["year"] - buy_year

    return {
        "years_to_payback": years_to_payback,
        "total_dividend": round(total_cash_dividend, 2),
        "final_shares": int(current_shares),
        "payback_ratio": round(total_cash_dividend / total_cost * 100, 2),
        "yearly_data": yearly_data,
    }


def calculate_with_reinvest(events, buy_price, buy_shares, total_cost, price_df, buy_year):
    """策略二：每笔分红到账后按其除息日股价再投入（100 股整数倍），按年汇总输出。"""
    current_shares = float(buy_shares)
    total_cash_dividend = 0
    total_cash_used_for_reinvest = 0
    years_to_payback = None
    yearly_data = []
    cash_balance = 0.0
    year_rows: dict[int, dict] = {}
    cumulative_by_year: dict[int, float] = {}
    state_by_year: dict[int, tuple[int, float]] = {}

    for div in events:
        year = div["year"]
        if year not in year_rows:
            year_rows[year] = {
                "year": year,
                "cash_per_share": 0.0,
                "stock_bonus_per_share": 0.0,
                "stock_transfer_per_share": 0.0,
                "yearly_cash_dividend": 0.0,
                "shares_before_dividend": int(current_shares),
                "new_shares_from_bonus": 0,
                "new_shares_from_transfer": 0,
                "new_shares_from_reinvest": 0,
                "cash_used_for_reinvest": 0.0,
            }
        row = year_rows[year]

        cash_dividend = current_shares * div["cash_dividend"]

        total_bonus_shares = current_shares * div["stock_dividend"]
        stock_bonus = int(total_bonus_shares)
        fractional_bonus = total_bonus_shares - stock_bonus

        total_transfer_shares = current_shares * div["stock_transfer"]
        stock_transfer = int(total_transfer_shares)
        fractional_transfer = total_transfer_shares - stock_transfer

        # 零股按面值 1 元/股折算为现金补偿
        fractional_cash = (fractional_bonus + fractional_transfer) * 1.0
        cash_dividend += fractional_cash
        total_cash_dividend += cash_dividend

        current_shares += stock_bonus + stock_transfer

        cash_balance += cash_dividend
        shares_from_reinvest = 0
        cash_used_this_event = 0.0

        # 买入价取本笔分红的除息日收盘价；拿不到时回退到该年均价
        if price_df is not None and cash_balance > 0:
            reinvest_price = None
            divid_date = div.get("date", "")
            if divid_date and len(divid_date) >= 10:
                try:
                    ex_date = pd.to_datetime(divid_date[:10])
                    after_ex = price_df[price_df["date"] >= ex_date]
                    if not after_ex.empty:
                        reinvest_price = float(after_ex.iloc[0]["close"])
                except Exception:
                    pass
            if reinvest_price is None:
                year_prices = price_df[price_df["date"].dt.year == year]
                if not year_prices.empty:
                    reinvest_price = float(year_prices["close"].mean())

            if reinvest_price and reinvest_price > 0:
                shares_can_buy = int(cash_balance / reinvest_price / 100) * 100
                if shares_can_buy >= 100:
                    cash_needed = shares_can_buy * reinvest_price
                    shares_from_reinvest = shares_can_buy
                    cash_used_this_event = cash_needed
                    cash_balance -= cash_needed
                    current_shares += shares_from_reinvest
                    total_cash_used_for_reinvest += cash_used_this_event

        row["cash_per_share"] += div["cash_dividend"]
        row["stock_bonus_per_share"] += div["stock_dividend"]
        row["stock_transfer_per_share"] += div["stock_transfer"]
        row["yearly_cash_dividend"] += cash_dividend
        row["new_shares_from_bonus"] += stock_bonus
        row["new_shares_from_transfer"] += stock_transfer
        row["new_shares_from_reinvest"] += shares_from_reinvest
        row["cash_used_for_reinvest"] += cash_used_this_event
        cumulative_by_year[year] = total_cash_dividend
        state_by_year[year] = (int(current_shares), round(cash_balance, 2))

        if years_to_payback is None and total_cash_dividend >= total_cost:
            years_to_payback = year - buy_year

    # 输出仍保持每年一行，字段与原接口一致
    for year in sorted(year_rows):
        row = year_rows[year]
        yearly_data.append(
            {
                "year": year,
                "cash_per_share": row["cash_per_share"],
                "stock_bonus_per_share": row["stock_bonus_per_share"],
                "stock_transfer_per_share": row["stock_transfer_per_share"],
                "yearly_cash_dividend": round(row["yearly_cash_dividend"], 2),
                "total_cash_dividend": round(cumulative_by_year[year], 2),
                "shares_before_dividend": row["shares_before_dividend"],
                "new_shares_from_bonus": row["new_shares_from_bonus"],
                "new_shares_from_transfer": row["new_shares_from_transfer"],
                "new_shares_from_reinvest": row["new_shares_from_reinvest"],
                "cash_used_for_reinvest": round(row["cash_used_for_reinvest"], 2),
                "cash_balance": state_by_year[year][1],
                "shares_after": state_by_year[year][0],
                "payback_ratio": round(cumulative_by_year[year] / total_cost * 100, 2),
            }
        )

    return {
        "years_to_payback": years_to_payback,
        "total_dividend": round(total_cash_dividend, 2),
        "total_reinvested": round(total_cash_used_for_reinvest, 2),
        "remaining_cash": round(cash_balance, 2),
        "final_shares": int(current_shares),
        "payback_ratio": round(total_cash_dividend / total_cost * 100, 2),
        "yearly_data": yearly_data,
    }


def calculate(stock_code, buy_year, buy_price, buy_shares, dividend_df, price_df) -> dict:
    """回本计算主函数。失败时返回 {"error": 原因}，成功时返回完整结果。"""
    if dividend_df is None or dividend_df.empty:
        return {"error": "未查询到分红数据（该股票可能在此期间没有分红）"}
    if price_df is None or price_df.empty:
        return {"error": "无法获取股价数据"}

    if buy_price is not None and (buy_price <= 0 or not math.isfinite(buy_price)):
        return {"error": "买入价格必须大于0"}

    # 未手动输入买入价时取买入年份第一个交易日收盘价，否则取整个数据集最早价格
    if buy_price is None:
        year_data = price_df[price_df["date"].dt.year == buy_year]
        if not year_data.empty:
            buy_price = float(year_data.sort_values("date").iloc[0]["close"])
        else:
            buy_price = float(price_df.iloc[0]["close"])

    if buy_price <= 0 or not math.isfinite(buy_price):
        return {"error": "获取的股价无效（≤0），请手动输入买入价格"}

    dividends = parse_dividends(dividend_df, buy_year)
    if not dividends:
        return {"error": "该股票在指定年份后没有分红记录"}

    events = parse_dividend_events(dividend_df, buy_year)
    total_cost = buy_price * buy_shares
    return {
        "stock_code": stock_code,
        "buy_year": buy_year,
        "buy_price": buy_price,
        "buy_shares": buy_shares,
        "total_cost": round(total_cost, 2),
        "dividends": dividends,
        "without_reinvest": calculate_without_reinvest(
            dividends, buy_price, buy_shares, total_cost, buy_year
        ),
        "with_reinvest": calculate_with_reinvest(
            events, buy_price, buy_shares, total_cost, price_df, buy_year
        ),
    }
