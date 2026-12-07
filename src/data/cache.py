import functools
import inspect
import json
import os
import sqlite3
import threading
import time

from pydantic import TypeAdapter


class Cache:
    def __init__(self, db_path: str = "cache.db", default_ttl: int = 3600):
        self.db_path = db_path
        self.default_ttl = default_ttl
        #When True (the CLI's --no-cache), @cached skips reads but still writes fresh results
        self.skip_reads = False
        #One connection shared across threads, so every statement goes through the lock.
        #Needed before sync tools move to asyncio.to_thread.
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        with self._lock:
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS cache "
                "(key TEXT PRIMARY KEY, value TEXT, expires_at REAL)"
            )
            #get() only removes expired rows it happens to read; this keeps cache.db from growing forever
            self.conn.execute("DELETE FROM cache WHERE expires_at < ?", (time.time(),))
            self.conn.commit()

    def get(self, key: str):
        with self._lock:
            row = self.conn.execute(
                "SELECT value, expires_at FROM cache WHERE key = ?", (key,)
            ).fetchone()

            if row is None:
                return None

            value, expires_at = row
            if time.time() > expires_at:
                self.conn.execute("DELETE FROM cache WHERE key = ?", (key,))
                self.conn.commit()
                return None

        return json.loads(value)

    def set(self, key: str, value, ttl: int = None):
        expires_at = time.time() + (ttl or self.default_ttl)
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO cache (key, value, expires_at) VALUES (?, ?, ?)",
                (key, json.dumps(value), expires_at),
            )
            self.conn.commit()

    def delete(self, prefix: str) -> int:
        """Delete every entry whose key starts with prefix, e.g. "quote_NVDA". Returns the count.

        Uses substr() rather than LIKE: keys contain "_", which LIKE treats as a wildcard.
        """
        with self._lock:
            cursor = self.conn.execute(
                "DELETE FROM cache WHERE substr(key, 1, ?) = ?", (len(prefix), prefix)
            )
            self.conn.commit()
            return cursor.rowcount

    def clear(self):
        with self._lock:
            self.conn.execute("DELETE FROM cache")
            self.conn.commit()

#Singleton instance of cache, created on first use so importing this module has no side effects.
#Tests can point it elsewhere by assigning cache._cache = Cache(tmp_path / "cache.db")
_cache = None
_cache_init_lock = threading.Lock()

def get_cache() -> Cache:
    global _cache
    if _cache is None:
        #Locked so two threads hitting a cold cache don't each open their own connection
        with _cache_init_lock:
            if _cache is None:
                from config.settings import settings
                os.makedirs(os.path.dirname(settings.CACHE_DB_PATH) or ".", exist_ok=True)
                _cache = Cache(settings.CACHE_DB_PATH, settings.CACHE_TTL)
    return _cache

def cached(key_prefix: str, ttl: int, model_name):
    def decorator(func):
        sig = inspect.signature(func)
        adapter = TypeAdapter(model_name)

        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            bound = sig.bind(*args, **kwargs)
            bound.apply_defaults()
            parts = [str(v) for k, v in bound.arguments.items() if k != "self"]
            key = "_".join([key_prefix] + parts)

            cache = get_cache()
            value = None if cache.skip_reads else cache.get(key)
            if value is not None:
                return adapter.validate_python(value)

            result = func(*args, **kwargs)
            #Don't cache empty responses ([], {}, "") — they're often transient provider failures
            if result:
                cache.set(key, adapter.dump_python(result, mode="json"), ttl)
            return result
        return wrapper
    return decorator
    