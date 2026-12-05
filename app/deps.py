"""应用级单例：baostock 客户端与数据服务。"""

from __future__ import annotations

from fastapi import Request

from .config import Settings, settings as default_settings
from .services import bs_patch
from .services.baostock_client import BaostockClient
from .services.bs_patch import configure as configure_patch
from .services.data_service import DataService


def build(settings: Settings | None = None) -> tuple[BaostockClient, DataService]:
    cfg = settings or default_settings
    configure_patch(cfg.connect_timeout, cfg.read_timeout, cfg.total_deadline)
    bs_patch.apply(cfg.bs_host, cfg.bs_port)
    client = BaostockClient(job_timeout=cfg.job_timeout, idle_relogin=cfg.idle_relogin)
    service = DataService(
        client,
        stock_list_ttl=cfg.stock_list_ttl,
        dividend_ttl=cfg.dividend_ttl,
        price_ttl=cfg.price_ttl,
        result_ttl=cfg.result_ttl,
        min_buy_year=cfg.min_buy_year,
    )
    return client, service


def get_client(request: Request):
    return request.app.state.client


def get_data_service(request: Request):
    return request.app.state.data_service


def get_settings(request: Request):
    return request.app.state.settings
