"""端到端：真实 baostock 库 + 网络补丁 + 工作线程 + 缓存 + API，对端是本地假服务器。"""

import time

import baostock.common.context as context
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.fake_bs_server import FakeBsServer, point_baostock_at


@pytest.fixture
def server():
    s = FakeBsServer()
    s.start()
    yield s
    s.stop()
    context.default_socket = None


@pytest.fixture
def client(server, monkeypatch):
    point_baostock_at(server, monkeypatch)
    app = create_app(Settings(warmup=False, log_level="WARNING", idle_relogin=0))
    with TestClient(app) as c:
        yield c


def test_full_stack_through_real_library(client, server):
    assert client.get("/api/health").json()["data"]["status"] == "connecting"

    r = client.get("/api/search_stock", params={"keyword": "6005"})
    assert r.json()["data"] == [{"代码": "600519", "名称": "贵州茅台"}]
    r = client.get("/api/search_stock", params={"keyword": "银行"})
    assert [d["代码"] for d in r.json()["data"]] == ["600000", "000001"]  # sh.900001 被过滤
    assert server.logins == 1

    health = client.get("/api/health").json()["data"]
    assert health["status"] == "ok" and health["logged_in"] is True

    r = client.post("/api/calculate", json={"stock_code": "600000", "buy_year": 2015, "buy_shares": 1000})
    body = r.json()
    assert body["success"] is True, body
    data = body["data"]
    assert data["buy_price"] == 10.0 and data["total_cost"] == 10000.0
    assert [d["year"] for d in data["dividends"]] == list(range(2015, 2025))
    assert data["without_reinvest"]["years_to_payback"] == 9
    assert data["without_reinvest"]["total_dividend"] == 10000.0
    r2 = data["with_reinvest"]
    assert r2["years_to_payback"] == 7
    assert r2["final_shares"] == 2500
    assert r2["total_reinvested"] == 15000.0
    assert r2["remaining_cash"] == 600.0

    # 第二次计算：同参数命中结果缓存，不再发起任何网络请求
    before = server.requests
    again = client.post("/api/calculate", json={"stock_code": "600000", "buy_year": 2015, "buy_shares": 1000})
    assert again.json()["data"] == data
    assert server.requests == before
    assert again.headers["content-type"].startswith("application/json")

    # 不同年份：分红只到 2024，2016 年买入 9 年累计 9000 不够回本；行情直接命中缓存
    third = client.post("/api/calculate", json={"stock_code": "600000", "buy_year": 2016, "buy_shares": 1000})
    assert third.json()["success"] is True
    assert third.json()["data"]["without_reinvest"]["years_to_payback"] is None
    assert third.json()["data"]["without_reinvest"]["total_dividend"] == 9000.0
    stats = client.get("/api/health").json()["data"]["cache"]
    assert stats["prices"]["size"] == 1 and stats["results"]["size"] == 2


def test_unconnectable_server_fails_fast_with_503(monkeypatch):
    import baostock.common.contants as cons

    monkeypatch.setattr(cons, "BAOSTOCK_SERVER_IP", "127.0.0.1")
    monkeypatch.setattr(cons, "BAOSTOCK_SERVER_PORT", 1)  # 无人监听
    app = create_app(Settings(warmup=False, log_level="WARNING", connect_timeout=2.0))
    with TestClient(app) as c:
        t0 = time.monotonic()
        r = c.get("/api/search_stock", params={"keyword": "600"})
        assert r.status_code == 503
        assert "数据源暂不可用" in r.json()["error"]
        assert time.monotonic() - t0 < 5
        # 服务本身没有卡死
        assert c.get("/").status_code == 200
    context.default_socket = None


def test_session_drop_mid_query_triggers_relogin_and_success(monkeypatch):
    server = FakeBsServer(drop_after=12)
    server.start()
    try:
        point_baostock_at(server, monkeypatch)
        app = create_app(Settings(warmup=False, log_level="WARNING", idle_relogin=0))
        with TestClient(app) as c:
            r = c.post("/api/calculate", json={"stock_code": "600000", "buy_year": 2015, "buy_shares": 1000})
            assert r.json()["success"] is True, r.json()
            assert server.logins >= 2  # 第 12 个请求后被断开，客户端自动重登并重试
            assert c.get("/api/health").json()["data"]["status"] == "ok"
    finally:
        server.stop()
        context.default_socket = None
