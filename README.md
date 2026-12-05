# 分红回本年限计算器

计算股票分红多少年能覆盖买入成本的 Web 应用，支持"红利再投入"和"不再投入"两种策略对比。
**前后端合一**：一个 FastAPI 进程、一个端口、一条启动命令，不需要 Node。

## 功能特性

- 🔍 **股票搜索** — 代码 / 名称模糊搜索，键盘 ↑↓ 选择，请求防抖与取消
- 📊 **回本年限** — 两种策略并列对比，回本比例进度环、回本点在图表上直接标注
- 📈 **分红走势** — ECharts 三视图：累计分红 vs 成本、年度分红、持股变化
- 📋 **年度明细** — 按策略切换，回本年份高亮，一键导出 CSV
- 🌗 **浅色 / 深色主题** — 自动跟随系统，手动切换后记忆
- 📱 **响应式** — 桌面双栏、移动端单列

## 技术栈

| 层 | 选型 |
|----|------|
| 服务 | Python 3.10+ · FastAPI · Uvicorn |
| 页面 | Jinja2 模板 + Vue 3（本地化，无构建）+ ECharts 5 |
| 数据 | [baostock](http://baostock.com/) 0.9.4（官方公共 API 已迁至 `public-api.baostock.com`，0.8.x 会被服务端拒绝） |
| 测试 | pytest |

Vue 与 ECharts 放在 `app/static/vendor/`，不依赖任何 CDN。

## 快速开始

```bash
# macOS / Linux
./start.sh

# Windows
start.bat

# 或手动
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

打开 http://127.0.0.1:8000

### 配置（环境变量，均可选）

| 变量 | 默认 | 说明 |
|------|------|------|
| `DIVIDEND_HOST` / `DIVIDEND_PORT` | `0.0.0.0` / `8000` | 服务监听地址 |
| `DIVIDEND_CONNECT_TIMEOUT` | `10` | 连接数据源超时（秒） |
| `DIVIDEND_READ_TIMEOUT` | `15` | 单次读取超时（秒） |
| `DIVIDEND_JOB_TIMEOUT` | `60` | 单个查询任务的总超时（秒），超时自动换线程重连 |
| `DIVIDEND_IDLE_RELOGIN` | `480` | 会话空闲超过该秒数后，下次使用前主动重登 |
| `DIVIDEND_STOCK_LIST_TTL` / `DIVIDEND_DIVIDEND_TTL` / `DIVIDEND_PRICE_TTL` | 6h / 24h / 6h | 各类数据缓存时长 |
| `DIVIDEND_BS_HOST` / `DIVIDEND_BS_PORT` | 官方地址 | 数据源地址覆盖（走代理或自建中转时用） |

## 项目结构

```
dividend_cal/
├── app/
│   ├── main.py              # 应用入口：lifespan、模板、静态资源
│   ├── config.py            # 所有运行参数
│   ├── deps.py              # 客户端 / 数据服务单例
│   ├── routers/
│   │   ├── pages.py         # GET /
│   │   └── api.py           # /api/*
│   ├── services/
│   │   ├── bs_patch.py      # baostock 网络层安全补丁（超时、空字节保护）
│   │   ├── baostock_client.py # 单工作线程 + 任务队列 + 任务超时 + 监管恢复
│   │   ├── bs_ops.py        # 具体查询操作
│   │   ├── cache.py         # TTL 缓存
│   │   ├── data_service.py  # 业务数据集（股票列表 / 分红 / 行情 / 结果缓存）
│   │   └── dividend.py      # 回本计算（纯函数）
│   ├── templates/index.html
│   └── static/              # css / js / vendor
├── tests/                   # 单测 + 按真实线协议实现的本地假数据源
├── scripts/dev_fake.py      # 用假数据源启动（无网络 / 前端开发用）
├── docs/优化方案.md          # 本次重构的设计文档
├── run.py
└── requirements.txt
```

## 稳定性设计

原版本运行久了会卡死，根因是 baostock 的 socket 没有超时、接收循环在连接断开后会死循环，而全局锁被永久占用导致线程池耗尽。现在：

1. **网络层补丁**：socket 设超时；`recv()` 返回空字节立即断开，不再空转。
2. **单工作线程 + 任务队列**：所有数据源 I/O 串行在一个线程里执行，请求线程最多等 `JOB_TIMEOUT` 秒。
3. **监管恢复**：任务超时 → 关闭 socket → 换新工作线程；挂住的线程被隔离，不影响进程。
4. **主动重登**：会话空闲过久先重登；任何调用失败自动重登并重试一次。
5. **缓存**：股票列表 / 分红 / 行情 / 计算结果都有 TTL 缓存，重复计算不走网络。

`GET /api/health` 可查看工作线程、连接状态、恢复次数与缓存命中。

## API

| 接口 | 方法 | 说明 |
|------|------|------|
| `/api/search_stock?keyword=xxx` | GET | 搜索股票（最多 20 条） |
| `/api/calculate` | POST | 计算分红回本 |
| `/api/stock_info/{code}` | GET | 股票名称 |
| `/api/health` | GET | 数据源与缓存状态 |
| `/api/docs` | GET | OpenAPI 文档 |

响应统一为 `{"success": true, "data": ...}` 或 `{"success": false, "error": "..."}`。
数据源不可用返回 503，查询失败返回 502，参数错误返回 422。

```json
POST /api/calculate
{ "stock_code": "600519", "buy_year": 2015, "buy_price": 200, "buy_shares": 1000 }
```

## 计算口径

- **不再投入**：现金分红累计，不买股；送股 / 转增增加持股但不计入回本金额
- **再投入**：每笔分红到账后单独按 **该笔分红的除权除息日收盘价** 买入（100 股整数倍，无该日价格时回退到当年均价）；余额结转到下一笔分红，年度明细仍按年汇总，已投入现金仍计入回本
- **分红记录去重**：同一笔分红若被数据源重复返回，按关键字段去重后再计算，避免每股分红被放大
- **跨年除息**：年初买入时会额外拉取上一财报年度，避免漏掉“上一年财报、今年除息”的分红
- 回本判定：累计现金分红 ≥ 买入总成本
- 买入价留空时取买入年份首个交易日收盘价（不复权）

## 测试

```bash
pip install -r requirements-dev.txt
pytest
```

测试不访问外网：`tests/fake_bs_server.py` 按 baostock 真实线协议实现了本地假服务器，
真实的 baostock 库代码会通过它跑完整链路，包括"查询中途断线后自动重登"的回归用例。

## 说明

- 数据来源于第三方接口，仅供参考，不构成任何投资建议
- 股价为不复权价格
- 2026-12 实测：官方公共 API 已迁至 `public-api.baostock.com:10030`，旧域名 `www.baostock.com` 的 10030 端口不通；服务端会拒绝 0.8.x 客户端，必须升级到 0.9.x。0.9.4 的网络层仍有 socket 无超时和接收死循环问题，所以本项目的补丁仍然必要。

## License

MIT
