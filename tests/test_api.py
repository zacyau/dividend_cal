"""API 层：不访问网络，用假数据服务验证接口契约。"""

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.baostock_client import DataSourceTimeout


@pytest.fixture
def settings():
    return Settings(warmup=False, log_level="WARNING")


@pytest.fixture
def fake_df():
    return pd.DataFrame({"code": ["sh.600000", "sz.000001", "sh.601398"], "代码": ["600000", "000001", "601398"],
                         "名称": ["浦发银行", "平安银行", "工商银行"]})


def _no_network(*args, **kwargs):
    raise RuntimeError("no network in tests")


@pytest.fixture
def client(settings, fake_df, monkeypatch):
    monkeypatch.setattr("baostock.login", _no_network)
    app = create_app(settings)
    with TestClient(app) as c:
        svc = app.state.data_service
        monkeypatch.setattr(svc, "get_stock_list", lambda: fake_df)
        yield c


def test_index_page_renders(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "分红回本年限计算器" in r.text
    assert "/static/vendor/vue.global.prod.js" in r.text


def test_search_stock(client):
    r = client.get("/api/search_stock", params={"keyword": "601"})
    assert r.json()["success"] is True
    assert r.json()["data"] == [{"代码": "601398", "名称": "工商银行"}]
    assert client.get("/api/search_stock", params={"keyword": "("}).json()["data"] == []  # 正则特殊字符按字面处理


def test_stock_info(client):
    assert client.get("/api/stock_info/600000").json()["data"] == {"code": "600000", "name": "浦发银行"}
    assert client.get("/api/stock_info/999999").json()["success"] is False


def test_calculate_validation_errors(client):
    cases = [
        ({"stock_code": "60000", "buy_year": 2015}, "6 位数字"),
        ({"stock_code": "600000", "buy_year": 1980}, "买入年份"),
        ({"stock_code": "600000", "buy_year": 2015, "buy_price": -1}, "买入价格必须大于0"),
        ({"stock_code": "600000", "buy_year": 2015, "buy_shares": 0}, "买入股数必须大于0"),
    ]
    for payload, fragment in cases:
        body = client.post("/api/calculate", json=payload).json()
        assert body["success"] is False and fragment in body["error"], payload


def test_calculate_malformed_body_returns_friendly_error(client):
    r = client.post("/api/calculate", json={"stock_code": "600000", "buy_year": "abc"})
    assert r.status_code == 422
    assert r.json()["success"] is False
    assert "buy_year" in r.json()["error"]


def test_calculate_success(client, monkeypatch):
    payload = {"result": "ok"}
    captured = {}

    def fake_calculate(code, year, price, shares):
        captured.update({"code": code, "year": year, "price": price, "shares": shares})
        return payload

    monkeypatch.setattr(client.app.state.data_service, "calculate", fake_calculate)
    r = client.post("/api/calculate", json={"stock_code": " 600000 ", "buy_year": 2015, "buy_price": None, "buy_shares": 1000})
    assert r.json() == {"success": True, "data": payload}
    assert captured == {"code": "600000", "year": 2015, "price": None, "shares": 1000}


def test_calculate_business_error_keeps_200(client, monkeypatch):
    monkeypatch.setattr(client.app.state.data_service, "calculate", lambda *a: {"error": "没有分红"})
    r = client.post("/api/calculate", json={"stock_code": "600000", "buy_year": 2015})
    assert r.status_code == 200
    assert r.json() == {"success": False, "error": "没有分红"}


def test_calculate_timeout_returns_503(client, monkeypatch):
    def slow(*a):
        raise DataSourceTimeout("超时")

    monkeypatch.setattr(client.app.state.data_service, "calculate", slow)
    r = client.post("/api/calculate", json={"stock_code": "600000", "buy_year": 2015})
    assert r.status_code == 503
    assert r.json()["success"] is False


def test_health_shape(client):
    data = client.get("/api/health").json()["data"]
    assert data["worker_alive"] is True
    assert data["status"] == "connecting"
    assert {"queue_depth", "recoveries", "cache", "timeouts"} <= set(data)
