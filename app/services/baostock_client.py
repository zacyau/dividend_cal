"""
baostock 访问客户端：单工作线程 + 任务队列 + 任务级超时 + 监管恢复。

baostock 整个进程只有一个全局 socket，因此最贴合它的模型是"一个专用线程串行执行
所有 I/O"。请求线程只提交任务并限时等待，永远不会无限期阻塞；一旦某个任务超时，
监管逻辑会关闭 socket、换一个新工作线程，把挂住的线程隔离掉。
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Any, Callable

import baostock as bs

from . import bs_patch

log = logging.getLogger(__name__)


class DataSourceError(Exception):
    """数据源不可用。"""


class DataSourceTimeout(DataSourceError):
    """任务超时。"""


class DataSourceUnavailable(DataSourceError):
    """登录失败或服务关闭中。"""


class _Job:
    __slots__ = ("fn", "args", "done", "result", "error", "enqueued_at", "started_at", "finished_at")

    def __init__(self, fn: Callable, args: tuple):
        self.fn = fn
        self.args = args
        self.done = threading.Event()
        self.result: Any = None
        self.error: BaseException | None = None
        self.enqueued_at = time.monotonic()
        self.started_at: float | None = None
        self.finished_at: float | None = None


class BaostockClient:
    def __init__(self, *, job_timeout: float = 60.0, idle_relogin: float = 480.0):
        bs_patch.apply()
        self.job_timeout = job_timeout
        self.idle_relogin = idle_relogin
        self._queue: queue.Queue = queue.Queue()
        self._lock = threading.RLock()
        self._worker: threading.Thread | None = None
        self._stopping = False
        self._logged_in = False
        self._last_active = 0.0
        self.last_success_at: float | None = None
        self.last_error: str | None = None
        self.recoveries = 0
        self.last_recovery_at = 0.0

    # ---------- 生命周期 ----------

    def start(self) -> None:
        bs_patch.apply()
        self._stopping = False
        self._spawn_worker()

    def stop(self) -> None:
        self._stopping = True
        self._logged_in = False
        self._queue.put(None)
        bs_patch.reset_session()

    def _spawn_worker(self) -> None:
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._loop, name="baostock-worker", daemon=True)
                self._worker.start()

    # ---------- 对外接口 ----------

    def submit(self, fn: Callable, *args, timeout: float | None = None) -> Any:
        """提交任务并限时等待结果。"""
        if self._stopping:
            raise DataSourceUnavailable("服务正在关闭")
        self._spawn_worker()
        job = _Job(fn, args)
        self._queue.put(job)
        wait = timeout or self.job_timeout
        if not job.done.wait(wait):
            self._recover(job)
            raise DataSourceTimeout(f"数据源在 {int(wait)} 秒内未响应，已自动重连，请稍后重试")
        if job.error is not None:
            raise job.error
        return job.result

    def submit_async(self, fn: Callable, *args) -> None:
        """只入队不等待（启动预热用）。"""
        if self._stopping:
            return
        self._spawn_worker()
        self._queue.put(_Job(fn, args))

    def stats(self) -> dict:
        worker = self._worker
        sock = bs_patch.current_socket()
        return {
            "worker_alive": bool(worker and worker.is_alive()),
            "logged_in": bool(self._logged_in and bs_patch.socket_alive(sock)),
            "queue_depth": self._queue.qsize(),
            "recoveries": self.recoveries,
            "last_success_at": self.last_success_at,
            "last_error": self.last_error,
        }

    # ---------- 工作线程 ----------

    def _loop(self) -> None:
        me = threading.current_thread()
        while True:
            try:
                job = self._queue.get(timeout=0.5)
            except queue.Empty:
                if self._stopping or self._worker is not me:
                    break
                continue
            if job is None:
                break
            if self._worker is not me:
                # 本线程已被监管逻辑换掉，把任务放回队列交给新线程
                self._queue.put(job)
                break
            try:
                self._ensure_session()
                job.started_at = time.monotonic()
                job.result = self._run_with_retry(job.fn, job.args)
                self.last_success_at = time.monotonic()
                self.last_error = None
            except BaseException as ex:  # noqa: BLE001 - 把错误传回提交方
                job.error = ex
                self.last_error = f"{type(ex).__name__}: {ex}"
                log.warning("baostock 任务失败: %s", self.last_error)
            finally:
                job.finished_at = time.monotonic()
                job.done.set()
            if self._stopping:
                break

    def _is_current(self) -> bool:
        return self._worker is threading.current_thread()

    def _ensure_session(self) -> None:
        """只在工作线程内执行：没登录 / socket 已死 / 空闲过久 都重登。"""
        sock = bs_patch.current_socket()
        if not self._logged_in or not bs_patch.socket_alive(sock):
            self._login()
        elif self.idle_relogin > 0 and time.monotonic() - self._last_active > self.idle_relogin:
            log.info("baostock 会话空闲超过 %ds，主动重登", int(self.idle_relogin))
            self._login()

    def _login(self) -> None:
        if not self._is_current():
            raise DataSourceUnavailable("工作线程已被更换")
        bs_patch.reset_session()
        rs = bs.login()
        if rs.error_code != "0":
            self._logged_in = False
            raise DataSourceUnavailable(f"baostock 登录失败: {rs.error_msg}")
        self._logged_in = True
        self._last_active = time.monotonic()
        log.info("baostock 登录成功")

    def _run_with_retry(self, fn: Callable, args: tuple) -> Any:
        try:
            result = fn(*args)
        except Exception as ex:
            if not self._is_current():
                raise DataSourceUnavailable("工作线程已被更换") from ex
            log.warning("baostock 调用失败（%s），重登后重试一次", ex)
            self._login()
            result = fn(*args)
        self._last_active = time.monotonic()
        return result

    # ---------- 监管恢复 ----------

    def _recover(self, job: _Job) -> None:
        """任务超时：关闭 socket（让阻塞中的 recv 立即退出）并换新工作线程。"""
        with self._lock:
            if self.last_recovery_at > job.enqueued_at:
                return  # 别的请求已经触发过恢复，不重复换线程
            self.last_recovery_at = time.monotonic()
            self.recoveries += 1
            self._logged_in = False
            bs_patch.reset_session()
            old = self._worker
            self._worker = None
            self._spawn_worker()
            log.error(
                "任务 %s 超时，已关闭 socket 并更换工作线程（旧线程 %s 被隔离，第 %d 次恢复）",
                getattr(job.fn, "__name__", job.fn), old.name if old else None, self.recoveries,
            )
