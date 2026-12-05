"""
baostock 网络层安全补丁（monkey-patch，不修改库源码）。

baostock 0.8.9 / 0.9.4 的两个问题：
1. `SocketUtil.connect()` 创建的 socket 没有 settimeout，连接/读取会无限期阻塞；
2. `send_msg()` 的接收循环只有在收到结束符时才退出，对端关闭连接后 recv() 立刻返回
   空字节，循环永远不会结束（100% CPU 空转）。

本模块把这两个函数替换成带超时与退出保护的实现，其余行为（消息格式、解压、
返回值约定）与原实现保持一致。
"""

from __future__ import annotations

import logging
import socket
import time
import zlib

import baostock.common.contants as cons
import baostock.common.context as context
from baostock.util import socketutil

log = logging.getLogger(__name__)

TERMINATOR = b"<![CDATA[]]>\n"
_patched = False

# 可在测试中调小以加快用例
connect_timeout: float = 10.0
read_timeout: float = 15.0
total_deadline: float = 60.0


def configure(connect: float, read: float, deadline: float) -> None:
    global connect_timeout, read_timeout, total_deadline
    connect_timeout, read_timeout, total_deadline = connect, read, deadline


def current_socket():
    return getattr(context, "default_socket", None)


def socket_alive(sock) -> bool:
    if sock is None:
        return False
    try:
        return sock.fileno() != -1
    except Exception:
        return False


def close_socket(sock) -> None:
    """关闭指定 socket；只有它仍是当前会话 socket 时才清掉上下文引用。

    身份判断很重要：被监管逻辑换掉的旧线程在超时后也会走到这里，
    不能让它误关新线程刚建好的 socket。
    """
    if sock is None:
        return
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except Exception:
        pass
    try:
        sock.close()
    except Exception:
        pass
    if current_socket() is sock:
        context.default_socket = None


def reset_session() -> None:
    close_socket(current_socket())


def _connect(self, *args) -> None:
    """baostock 0.9.x 的 connect 接受 api_key 参数，这里兼容 0.8.x 的无参调用。"""
    sock = None
    try:
        api_key = str(args[0]) if args else ""
        host = cons.BAOSTOCK_VIP_SERVER_IP if api_key.startswith("bs-") else cons.BAOSTOCK_SERVER_IP
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(connect_timeout)
        sock.connect((host, cons.BAOSTOCK_SERVER_PORT))
        sock.settimeout(read_timeout)
        context.default_socket = sock
    except Exception as ex:
        if sock is not None:
            close_socket(sock)
        context.default_socket = None
        log.error("baostock 服务器连接失败: %s", ex)


def _send_msg(msg: str):
    """发送消息并接收完整响应；任何异常都关闭当前 socket 并返回 None。"""
    sock = current_socket()
    if sock is None:
        log.warning("baostock: 会话不存在，无法发送消息")
        return None
    try:
        sock.settimeout(read_timeout)
        sock.sendall(bytes(msg + "\n", encoding="utf-8"))
        receive = b""
        deadline = time.monotonic() + total_deadline
        while True:
            chunk = sock.recv(8192)
            if not chunk:
                raise ConnectionError("baostock 连接已被对端关闭")
            receive += chunk
            if receive[-13:] == TERMINATOR:
                break
            if time.monotonic() > deadline:
                raise TimeoutError("baostock 接收总时长超限")

        head_str = bytes.decode(receive[0:cons.MESSAGE_HEADER_LENGTH])
        head_arr = head_str.split(cons.MESSAGE_SPLIT)
        if head_arr[1] in cons.COMPRESSED_MESSAGE_TYPE_TUPLE:
            inner_len = int(head_arr[2])
            body = bytes.decode(
                zlib.decompress(receive[cons.MESSAGE_HEADER_LENGTH:cons.MESSAGE_HEADER_LENGTH + inner_len])
            )
            return head_str + body
        return bytes.decode(receive)
    except Exception as ex:
        log.warning("baostock 收发异常，已关闭当前连接: %s", ex)
        close_socket(sock)
        return None


def apply(host: str = "", port: int | None = None) -> None:
    global _patched
    if host:  # 只有显式指定了地址才覆盖（端口跟随地址一起生效）
        cons.BAOSTOCK_SERVER_IP = host
        cons.BAOSTOCK_SERVER_PORT = port or 10030
    if _patched:
        return
    socketutil.SocketUtil.connect = _connect
    socketutil.send_msg = _send_msg
    _patched = True
    log.info("baostock 网络补丁已生效（%s:%s）", cons.BAOSTOCK_SERVER_IP, cons.BAOSTOCK_SERVER_PORT)
