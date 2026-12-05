"""JSON API。业务错误统一返回 {"success": false, "error": 原因}。"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from ..deps import get_client, get_data_service, get_settings
from ..services.baostock_client import DataSourceError, DataSourceTimeout, DataSourceUnavailable
from ..services.bs_ops import BsQueryError
from ..services.data_service import DataService

log = logging.getLogger(__name__)
router = APIRouter()


class CalculateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    stock_code: str
    buy_year: int
    buy_price: Optional[float] = None
    buy_shares: int = 1000


def _fail(message: str, status: int = 200):
    return JSONResponse({"success": False, "error": message}, status_code=status)


def _handle(exc: Exception, what: str):
    if isinstance(exc, DataSourceTimeout):
        return _fail(str(exc), 503)
    if isinstance(exc, DataSourceUnavailable):
        return _fail(f"数据源暂不可用：{exc}", 503)
    if isinstance(exc, (DataSourceError, BsQueryError)):
        return _fail(f"数据查询失败：{exc}", 502)
    log.exception("%s 发生内部错误", what)
    return _fail("服务内部错误，请稍后重试", 500)


@router.get("/search_stock")
def search_stock(
    keyword: str = Query(default="", max_length=20),
    service: DataService = Depends(get_data_service),
):
    try:
        if service.get_stock_list().empty:
            return {"success": False, "error": "股票列表未加载，请稍后重试"}
        return {"success": True, "data": service.search_stock(keyword)}
    except Exception as exc:
        return _handle(exc, "搜索股票")


@router.post("/calculate")
def calculate(
    req: CalculateRequest,
    settings=Depends(get_settings),
    client=Depends(get_client),
    service=Depends(get_data_service),
):
    current_year = datetime.now().year
    if not req.stock_code or not req.buy_year:
        return {"success": False, "error": "请提供股票代码和买入年份"}
    code = req.stock_code.strip()
    if not re.fullmatch(r"\d{6}", code):
        return {"success": False, "error": "股票代码应为 6 位数字"}
    if not (settings.min_buy_year <= req.buy_year <= current_year):
        return {"success": False, "error": f"买入年份需在 {settings.min_buy_year} ~ {current_year} 之间"}
    if req.buy_price is not None and req.buy_price <= 0:
        return {"success": False, "error": "买入价格必须大于0"}
    if req.buy_shares <= 0:
        return {"success": False, "error": "买入股数必须大于0"}

    try:
        result = service.calculate(code, req.buy_year, req.buy_price, req.buy_shares)
    except Exception as exc:
        return _handle(exc, "计算")
    if "error" in result:
        return {"success": False, "error": result["error"]}
    return {"success": True, "data": result}


@router.get("/stock_info/{stock_code}")
def get_stock_info(stock_code: str, service: DataService = Depends(get_data_service)):
    try:
        if service.get_stock_list().empty:
            return {"success": False, "error": "股票列表未加载"}
        info = service.get_stock_info(stock_code)
        if info is None:
            return {"success": False, "error": "股票不存在"}
        return {"success": True, "data": info}
    except Exception as exc:
        return _handle(exc, "查询股票信息")


@router.get("/health")
def health(
    settings=Depends(get_settings),
    client=Depends(get_client),
    service: DataService = Depends(get_data_service),
):
    c = client.stats()
    if not c["worker_alive"]:
        status = "degraded"
    elif c["last_success_at"] is None:
        status = "connecting"
    else:
        status = "ok"
    return {
        "success": True,
        "data": {
            "status": status,
            "worker_alive": c["worker_alive"],
            "logged_in": c["logged_in"],
            "queue_depth": c["queue_depth"],
            "recoveries": c["recoveries"],
            "last_success_seconds_ago": (
                round(time.monotonic() - c["last_success_at"], 1) if c["last_success_at"] is not None else None
            ),
            "last_error": c["last_error"],
            "cache": service.stats(),
            "timeouts": {
                "connect": settings.connect_timeout,
                "read": settings.read_timeout,
                "job": settings.job_timeout,
                "idle_relogin": settings.idle_relogin,
            },
        },
    }
