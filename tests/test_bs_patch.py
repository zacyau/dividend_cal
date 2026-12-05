"""baostock 网络补丁：用真实的 socketpair 模拟三种远端行为。"""

import socket
import threading
import time

import baostock.common.contants as cons
import baostock.data.messageheader as msgheader
import baostock.common.context as context
from app.services import bs_patch


def _pair():
    return socket.socketpair()


def _patched_pair(read_timeout=0.5):
    bs_patch.apply()
    bs_patch.configure(connect=1.0, read=read_timeout, deadline=2.0)
    client, server = _pair()
    context.default_socket = client
    return client, server


def _ok_response(body="body-text"):
    return (msgheader.to_message_header("04", len(body)) + body + "<![CDATA[]]>\n").encode("utf-8")


def test_normal_response_roundtrip():
    client, server = _patched_pair()
    threading.Thread(target=lambda: (server.recv(1024), server.sendall(_ok_response())), daemon=True).start()
    assert bs_patch.socketutil.send_msg("ping").startswith(cons.BAOSTOCK_CLIENT_VERSION)
    assert bs_patch.socket_alive(client)


def test_peer_closes_immediately_does_not_spin():
    client, server = _patched_pair()
    server.close()
    t0 = time.monotonic()
    assert bs_patch.socketutil.send_msg("ping") is None
    assert time.monotonic() - t0 < 1.0  # 原实现会在这里 100% CPU 死循环
    assert context.default_socket is None
    assert not bs_patch.socket_alive(client)


def test_peer_closes_mid_message():
    client, server = _patched_pair()

    def serve():
        server.recv(1024)
        server.sendall(b"partial")  # 没有结束符就关闭
        server.close()

    threading.Thread(target=serve, daemon=True).start()
    assert bs_patch.socketutil.send_msg("ping") is None
    assert context.default_socket is None


def test_peer_never_responds_times_out():
    client, server = _patched_pair(read_timeout=0.3)
    server.setblocking(True)  # 保持连接但不回数据
    t0 = time.monotonic()
    assert bs_patch.socketutil.send_msg("ping") is None
    elapsed = time.monotonic() - t0
    assert 0.25 <= elapsed < 1.5
    server.close()


def test_send_without_session_returns_none():
    context.default_socket = None
    assert bs_patch.socketutil.send_msg("ping") is None


def test_close_socket_only_clears_context_when_identity_matches():
    client, server = _patched_pair()
    other, other_peer = _pair()
    context.default_socket = other  # 新线程已经建好了新 socket
    bs_patch.close_socket(client)  # 旧线程超时后关闭自己那个
    assert context.default_socket is other
    assert bs_patch.socket_alive(other)
    other_peer.close()


def test_library_callers_use_patched_send_msg():
    import baostock.util.socketutil as su

    assert su.send_msg is bs_patch._send_msg
    assert su.SocketUtil.connect is bs_patch._connect
