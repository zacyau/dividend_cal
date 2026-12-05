"""单工作线程客户端：挂起隔离、超时恢复、自动重登。不访问真实网络。"""

import threading
import time
from types import SimpleNamespace

import baostock as bs
import baostock.common.context as context
import pytest

from app.services import bs_patch
from app.services.baostock_client import BaostockClient, DataSourceUnavailable, DataSourceTimeout
from app.services.bs_ops import BsQueryError


class FakeSocket:
    def __init__(self):
        self.closed = False

    def fileno(self):
        return -1 if self.closed else 10

    def shutdown(self, *args):
        self.closed = True

    def close(self):
        self.closed = True

    def settimeout(self, *args):
        pass


@pytest.fixture
def login_counter(monkeypatch):
    state = SimpleNamespace(count=0, fail=False)

    def fake_login(*args, **kwargs):
        state.count += 1
        if state.fail:
            return SimpleNamespace(error_code="1", error_msg="network down")
        context.default_socket = FakeSocket()
        return SimpleNamespace(error_code="0", error_msg="success")

    monkeypatch.setattr(bs, "login", fake_login)
    return state


@pytest.fixture
def client(login_counter):
    c = BaostockClient(job_timeout=5, idle_relogin=0)
    c.start()
    yield c
    c.stop()
    context.default_socket = None


def test_submit_runs_job_and_logs_in_once(client, login_counter):
    assert client.submit(lambda: 1 + 1) == 2
    assert client.submit(lambda: "again") == "again"
    assert login_counter.count == 1
    assert client.stats()["worker_alive"] and client.stats()["logged_in"]


def test_dead_socket_triggers_relogin(client, login_counter):
    client.submit(lambda: bs_patch.close_socket(bs_patch.current_socket()))
    assert client.submit(lambda: "ok") == "ok"
    assert login_counter.count == 2


def test_hanging_job_times_out_and_worker_is_replaced(client, login_counter):
    release = threading.Event()

    def hang():
        release.wait(10)
        return "late"

    t0 = time.monotonic()
    with pytest.raises(DataSourceTimeout):
        client.submit(hang, timeout=0.4)
    assert time.monotonic() - t0 < 2.0
    assert client.recoveries == 1

    # 新线程立刻可用，不受挂起线程影响
    assert client.submit(lambda: "fresh") == "fresh"

    release.set()  # 旧线程醒来后必须自行退出，不能再碰 socket
    time.sleep(0.3)
    assert client.submit(lambda: "still-ok") == "still-ok"
    assert client.stats()["worker_alive"]


def test_second_timeout_after_recovery_does_not_replace_worker_again(client, login_counter):
    release = threading.Event()
    hang = lambda: release.wait(10)  # noqa: E731
    with pytest.raises(DataSourceTimeout):
        client.submit(hang, timeout=0.3)
    assert client.recoveries == 1
    release.set()
    time.sleep(0.3)
    # 新线程是健康的，正常任务不再触发恢复
    assert client.submit(lambda: 1) == 1
    assert client.recoveries == 1


def test_idle_session_is_relogged_in_proactively(login_counter):
    c = BaostockClient(job_timeout=5, idle_relogin=0.2)
    c.start()
    try:
        c.submit(lambda: 1)
        time.sleep(0.3)
        c.submit(lambda: 2)
        assert login_counter.count == 2
    finally:
        c.stop()


def test_login_failure_raises_unavailable(client, login_counter):
    login_counter.fail = True
    with pytest.raises(DataSourceUnavailable):
        client.submit(lambda: 1)


def test_failure_is_retried_once_after_relogin(client, login_counter):
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise BsQueryError("boom")
        return "recovered"

    assert client.submit(flaky) == "recovered"
    assert login_counter.count == 2


def test_persistent_failure_propagates(client, login_counter):
    with pytest.raises(ValueError):
        client.submit(lambda: (_ for _ in ()).throw(ValueError("bad")))
    assert client.stats()["last_error"]


def test_concurrent_submits_are_all_served(client):
    results = []
    lock = threading.Lock()

    def worker(i):
        value = client.submit(lambda x=i: x * 2)
        with lock:
            results.append(value)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(30)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert sorted(results) == [i * 2 for i in range(30)]


def test_stop_rejects_new_jobs(login_counter):
    c = BaostockClient(job_timeout=5, idle_relogin=0)
    c.start()
    c.stop()
    with pytest.raises(DataSourceUnavailable):
        c.submit(lambda: 1)
