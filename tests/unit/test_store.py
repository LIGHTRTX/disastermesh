from dmesh_core.store import StoreConfig, StoreForwardQueue


def test_order_priority_then_age():
    t = [0.0]
    s = StoreForwardQueue(clock=lambda: t[0])
    for i, p in enumerate([1, 3, 1, 2]):
        t[0] = i
        s.put((i,), "unit", p, b"x")
    assert [i.key[0] for i in s.ordered()] == [1, 3, 0, 2]


def test_capacity_eviction_and_rejection():
    s = StoreForwardQueue(StoreConfig(max_items=2))
    assert s.put((1,), "unit", 2, b"a") and s.put((2,), "unit", 2, b"b")
    assert s.put((3,), "unit", 2, b"c") and (1,) not in s  # same prio: oldest evicted
    assert not s.put((4,), "unit", 1, b"d")               # lower prio than all: rejected
    assert s.stats["rejected"] == 1
    assert not s.put((5,), "unit", 2, b"x" * (s.cfg.max_bytes + 1))


def test_bytes_limit():
    s = StoreForwardQueue(StoreConfig(max_bytes=10))
    s.put((1,), "unit", 1, b"12345678")
    s.put((2,), "unit", 1, b"1234")
    assert s.nbytes <= 10 and (2,) in s


def test_ttl_and_telemetry_cap():
    t = [0.0]
    s = StoreForwardQueue(StoreConfig(max_telemetry_items=3, ttl_s_by_priority={1: 5.0}), clock=lambda: t[0])
    for i in range(6):
        s.put(("t", i), "telemetry", 1, b"t")
    assert len(s) == 3
    t[0] = 6
    assert len(s.expire()) == 3 and len(s) == 0


def test_persistence(tmp_path):
    db = tmp_path / "s.sqlite"
    s = StoreForwardQueue(db_path=str(db))
    s.put((1, 2, 3), "unit", 2, b"payload", {"a": 1})
    s.put((9,), "unit", 2, b"gone")
    s.remove((9,))
    s.close()
    s2 = StoreForwardQueue(db_path=str(db))
    assert list(s2.items) == [(1, 2, 3)] and s2.items[(1, 2, 3)].data == b"payload"
    assert s2.items[(1, 2, 3)].meta == {"a": 1} and s2.stats["restored"] == 1
    s2.close()
