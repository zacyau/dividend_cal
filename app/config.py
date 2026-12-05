"""集中管理运行参数，可用环境变量覆盖。"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    # 服务
    host: str = os.getenv("DIVIDEND_HOST", "0.0.0.0")
    # 云端发布平台通过 PORT 注入端口；本地仍可用 DIVIDEND_PORT 覆盖
    port: int = int(os.getenv("PORT", os.getenv("DIVIDEND_PORT", "8000")))
    log_level: str = os.getenv("DIVIDEND_LOG_LEVEL", "INFO")

    # baostock 网络补丁（秒）
    connect_timeout: float = _env_float("DIVIDEND_CONNECT_TIMEOUT", 10.0)
    read_timeout: float = _env_float("DIVIDEND_READ_TIMEOUT", 15.0)
    total_deadline: float = _env_float("DIVIDEND_TOTAL_DEADLINE", 60.0)

    # 工作线程
    job_timeout: float = _env_float("DIVIDEND_JOB_TIMEOUT", 60.0)
    calculate_timeout: float = _env_float("DIVIDEND_CALCULATE_TIMEOUT", 90.0)
    idle_relogin: float = _env_float("DIVIDEND_IDLE_RELOGIN", 480.0)
    warmup: bool = _env_bool("DIVIDEND_WARMUP", True)

    # 缓存（秒）
    stock_list_ttl: float = _env_float("DIVIDEND_STOCK_LIST_TTL", 6 * 3600)
    dividend_ttl: float = _env_float("DIVIDEND_DIVIDEND_TTL", 24 * 3600)
    price_ttl: float = _env_float("DIVIDEND_PRICE_TTL", 6 * 3600)
    result_ttl: float = _env_float("DIVIDEND_RESULT_TTL", 3600)

    # 业务范围
    min_buy_year: int = 1990
    default_buy_shares: int = 1000

    # 数据源地址覆盖（一般不需要；走代理或自建中转时使用）
    bs_host: str = os.getenv("DIVIDEND_BS_HOST", "")
    bs_port: int = int(os.getenv("DIVIDEND_BS_PORT", "10030"))


settings = Settings()
