"""一条命令启动：python run.py"""

import uvicorn

from app.config import settings
from app.main import app  # noqa: F401 - uvicorn 通过字符串导入时需要


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,  # 长期运行不要开 reload，否则每次重载都会重新登录数据源
        log_level=settings.log_level.lower(),
    )
