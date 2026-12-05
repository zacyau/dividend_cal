"""数据服务：缓存粒度、按除息年份补齐分红等边界行为。"""

import pandas as pd

from app.services.data_service import DataService


class FakeClient:
    def __init__(self):
        self.years_requested = []

    def submit(self, fn, *args, **kwargs):
        if fn.__name__ == "fetch_dividend_years":
            bs_code, years = args
            self.years_requested.extend(years)
            out = {}
            for year in years:
                rows = []
                if bs_code == "sh.600036" and year == 2025:
                    # 2025 年财报的分红在 2026-01-16 除息
                    rows.append({
                        "dividPlanDate": "2025-12-30", "dividOperateDate": "2026-01-16",
                        "dividCashPsBeforeTax": "1.013", "dividStocksPs": "0", "dividReserveToStockPs": "",
                    })
                out[year] = pd.DataFrame(rows)
            return out
        if fn.__name__ == "fetch_price_history":
            return pd.DataFrame(columns=["date", "close"])
        return pd.DataFrame()


def test_prior_report_year_is_fetched_for_january_buyers():
    c = FakeClient()
    svc = DataService(c, min_buy_year=1990)
    df = svc.get_dividend_history("600036", 2026)
    assert 2025 in c.years_requested and 2026 in c.years_requested
    assert len(df) == 1
    assert df.iloc[0]["dividOperateDate"] == "2026-01-16"


def test_years_never_start_before_min_buy_year():
    c = FakeClient()
    svc = DataService(c, min_buy_year=1990)
    svc.get_dividend_history("600036", 1990)
    assert min(c.years_requested) == 1990
