"""Bounded store-and-forward buffer with priority, age and expiry rules.

Items survive gateway restarts when a SQLite path is given (stdlib sqlite3 only).
Ordering for forwarding: highest priority first, then oldest first.
Overflow policy: evict the lowest-priority, oldest item; a newcomer that is less
important than everything stored is rejected (never silently grows unbounded).
"""
from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass, field


@dataclass
class StoredItem:
    key: tuple
    kind: str              # "unit" | "telemetry" | "status"
    priority: int
    created: float         # wall-clock seconds (time.time) so expiry survives restart
    expires: float
    data: bytes
    meta: dict = field(default_factory=dict)


@dataclass
class StoreConfig:
    max_items: int = 256
    max_bytes: int = 8 * 1024 * 1024
    ttl_s_by_priority: dict = field(default_factory=lambda: {0: 60.0, 1: 300.0, 2: 900.0, 3: 3600.0})
    max_telemetry_items: int = 64


class StoreForwardQueue:
    def __init__(self, cfg: StoreConfig | None = None, db_path: str | None = None, clock=time.time):
        self.cfg = cfg or StoreConfig()
        self.clock = clock
        self.items: dict[tuple, StoredItem] = {}
        self.stats = {"stored": 0, "evicted": 0, "rejected": 0, "expired": 0, "removed": 0,
                      "restored": 0}
        self._db = None
        if db_path:
            self._db = sqlite3.connect(db_path)
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("""CREATE TABLE IF NOT EXISTS items (
                k TEXT PRIMARY KEY, kind TEXT, priority INT, created REAL, expires REAL,
                data BLOB, meta TEXT)""")
            self._db.commit()
            for k, kind, pr, cr, ex, data, meta in self._db.execute("SELECT * FROM items"):
                key = tuple(json.loads(k))
                self.items[key] = StoredItem(key, kind, pr, cr, ex, bytes(data), json.loads(meta))
                self.stats["restored"] += 1
            self.expire()

    # ------------------------------------------------------------------ helpers
    @property
    def nbytes(self) -> int:
        return sum(len(i.data) for i in self.items.values())

    def __len__(self):
        return len(self.items)

    def __contains__(self, key):
        return tuple(key) in self.items

    def _persist(self, item: StoredItem):
        if self._db:
            self._db.execute("INSERT OR REPLACE INTO items VALUES (?,?,?,?,?,?,?)",
                             (json.dumps(list(item.key)), item.kind, item.priority, item.created,
                              item.expires, item.data, json.dumps(item.meta)))
            self._db.commit()

    def _unpersist(self, key):
        if self._db:
            self._db.execute("DELETE FROM items WHERE k=?", (json.dumps(list(key)),))
            self._db.commit()

    def _evict_one(self, newcomer_priority: int, newcomer_created: float) -> bool:
        if not self.items:
            return False
        victim = min(self.items.values(), key=lambda i: (i.priority, i.created))
        if victim.priority > newcomer_priority:
            return False  # newcomer is the least important item: reject it instead
        self._delete(victim.key)
        self.stats["evicted"] += 1
        return True

    def _delete(self, key):
        self.items.pop(key, None)
        self._unpersist(key)

    # ------------------------------------------------------------------ API
    def put(self, key, kind: str, priority: int, data: bytes, meta: dict | None = None,
            ttl_s: float | None = None) -> bool:
        key = tuple(key)
        now = self.clock()
        if key in self.items:
            return True
        if len(data) > self.cfg.max_bytes:
            self.stats["rejected"] += 1
            return False
        if kind == "telemetry":
            tele = sorted((i for i in self.items.values() if i.kind == "telemetry"),
                          key=lambda i: i.created)
            while len(tele) >= self.cfg.max_telemetry_items:
                self._delete(tele.pop(0).key)
                self.stats["evicted"] += 1
        while len(self.items) >= self.cfg.max_items or self.nbytes + len(data) > self.cfg.max_bytes:
            if not self._evict_one(priority, now):
                self.stats["rejected"] += 1
                return False
        ttl = ttl_s if ttl_s is not None else self.cfg.ttl_s_by_priority.get(priority, 300.0)
        item = StoredItem(key, kind, priority, now, now + ttl, bytes(data), meta or {})
        self.items[key] = item
        self._persist(item)
        self.stats["stored"] += 1
        return True

    def remove(self, key) -> bool:
        key = tuple(key)
        if key in self.items:
            self._delete(key)
            self.stats["removed"] += 1
            return True
        return False

    def expire(self) -> list[tuple]:
        now = self.clock()
        gone = [k for k, i in self.items.items() if i.expires <= now]
        for k in gone:
            self._delete(k)
            self.stats["expired"] += 1
        return gone

    def ordered(self, exclude=()) -> list[StoredItem]:
        ex = {tuple(e) for e in exclude}
        return sorted((i for i in self.items.values() if i.key not in ex),
                      key=lambda i: (-i.priority, i.created))

    def snapshot(self) -> dict:
        by_prio: dict[int, int] = {}
        for i in self.items.values():
            by_prio[i.priority] = by_prio.get(i.priority, 0) + 1
        return {"items": len(self.items), "bytes": self.nbytes, "by_priority": by_prio,
                "capacity_items": self.cfg.max_items, "capacity_bytes": self.cfg.max_bytes,
                **self.stats}

    def close(self):
        if self._db:
            self._db.close()
            self._db = None
