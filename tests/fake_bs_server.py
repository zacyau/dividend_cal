"""
按 baostock 真实线协议实现的本地假服务器，用于端到端测试。

真实库代码（login / query_all_stock / query_dividend_data / query_history_k_data_plus）
通过网络层补丁后与本服务器通信，整个链路除"对端是假的"以外全部真实。
"""

from __future__ import annotations

import json
import socket
import threading

import baostock.common.contants as cons
import baostock.data.messageheader as msgheader

SPLIT = "\1"
TERMINATOR = "<![CDATA[]]>\n"
HEADER_LEN = cons.MESSAGE_HEADER_LENGTH

STOCKS = [
    ["sh.600000", "浦发银行", "1"],
    ["sz.000001", "平安银行", "1"],
    ["sh.600519", "贵州茅台", "1"],
    ["sh.900001", "自仪B股", "1"],  # B 股，应被过滤掉
]
DIV_FIELDS = ",".join(["code", "dividPlanDate", "dividOperateDate", "dividCashPsBeforeTax", "dividStocksPs", "dividReserveToStockPs"])
PRICE_FIELDS = "date,code,open,high,low,close,volume"


def _dividend_rows(code: str, year: int):
    if code != "sh.600000" or not (2015 <= year <= 2024):
        return []
    return [[code, f"{year}-04-01", f"{year}-07-01", "1.0", "0", "0"]]


def _price_rows(code: str):
    rows = []
    for year in range(2015, 2025):
        rows.append([f"{year}-01-05", code, "10", "10.5", "9.5", "10", "1000"])
        rows.append([f"{year}-07-01", code, "10", "10.5", "9.5", "10", "1000"])
    return rows


def _records(rows):
    # ResultData.setData 会先按空白切分再拼接，所以 JSON 内不能有空格
    return json.dumps({"record": rows}, separators=(",", ":"), ensure_ascii=False)


class FakeBsServer(threading.Thread):
    def __init__(self, drop_after: int | None = None):
        super().__init__(daemon=True)
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.logins = 0
        self.requests = 0
        self.drop_after = drop_after  # 处理完第 N 个请求后粗暴断开，模拟会话失效
        self._dropped = False
        self._stop = False
        self.conns = []

    def run(self):
        while not self._stop:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            self.conns.append(conn)
            self._serve(conn)

    def stop(self):
        self._stop = True
        for c in self.conns:
            try:
                c.close()
            except Exception:
                pass
        self.sock.close()

    def _serve(self, conn):
        conn.settimeout(5)
        buf = b""
        try:
            while not self._stop:
                chunk = conn.recv(65536)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    self.requests += 1
                    if self.drop_after is not None and self.requests > self.drop_after and not self._dropped:
                        self._dropped = True
                        conn.close()  # 不发响应直接断开（只断一次，模拟一次会话失效）
                        return
                    conn.sendall(self._respond(line.decode("utf-8")))
        except Exception:
            pass

    def _respond(self, line: str) -> bytes:
        body = line[HEADER_LEN:].split(SPLIT)[:-1]  # 去掉末尾的 crc32
        method, page = body[0], body[2]
        if method == "login":
            self.logins += 1
            return self._resp("01", ["0", "success", "login", "anonymous"])
        if method == "query_all_stock":
            rows = STOCKS if page == "1" else []
            return self._resp("36", ["0", "success", method, "anonymous", page, "10000", _records(rows), "2026-11-30", "code,code_name,ipoType"])
        if method == "query_dividend_data":
            code, year = body[4], int(body[5])
            rows = _dividend_rows(code, year) if page == "1" else []
            return self._resp("14", ["0", "success", method, "anonymous", page, "10000", _records(rows), code, str(year), "report", DIV_FIELDS])
        if method == "query_history_k_data_plus":
            code = body[4]
            rows = _price_rows(code) if page == "1" else []
            # 真实服务器用 "96"（压缩）；这里用未压缩类型，补丁按头类型决定是否解压
            return self._resp("95", ["0", "success", method, "anonymous", page, "10000", _records(rows), code, PRICE_FIELDS, body[6], body[7], "d", "3"])
        return self._resp("99", ["1", "unknown method", method, "anonymous", page, "10000", _records([])])

    @staticmethod
    def _resp(msg_type: str, fields: list[str]) -> bytes:
        body = SPLIT.join(fields)
        return (msgheader.to_message_header(msg_type, len(body)) + body + TERMINATOR).encode("utf-8")


def point_baostock_at(server: FakeBsServer, monkeypatch):
    monkeypatch.setattr(cons, "BAOSTOCK_SERVER_IP", "127.0.0.1")
    monkeypatch.setattr(cons, "BAOSTOCK_SERVER_PORT", server.port)
