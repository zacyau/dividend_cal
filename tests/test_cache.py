import threading
import time

from app.services.cache import TTLCache


def test_ttl_expiry():
    c = TTLCache(ttl=0.2)
    c.set("a", 1)
    assert c.get("a") == 1
    time.sleep(0.3)
    assert c.get("a") is None
    assert not c.has("a")


def test_get_or_load_loads_once_under_contention():
    c = TTLCache(ttl=10)
    loads = []
    gate = threading.Event()

    def loader():
        loads.append(1)
        gate.wait(2)
        return "value"

    results = []

    def worker():
        results.append(c.get_or_load("k", loader))

    gate.set()
    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert len(loads) == 1
    assert results == ["value"] * 20
    assert c.stats()["misses"] == 1 and c.stats()["hits"] == 19


def test_maxsize_evicts_oldest():
    c = TTLCache(ttl=10, maxsize=2)
    c.set("a", 1)
    c.set("b", 2)
    c.set("c", 3)
    assert c.stats()["size"] == 2
    assert c.get("a") is None and c.get("c") == 3
