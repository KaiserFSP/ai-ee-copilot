"""
Agent response caching layer — avoids duplicate LLM calls.
Uses disk-based LRU cache with TTL.
"""
import json
import hashlib
import time
import asyncio
from pathlib import Path
from typing import Optional, Any, Dict, Tuple
from dataclasses import dataclass, field
from collections import OrderedDict
import threading


@dataclass
class CacheEntry:
    """A cached agent response."""
    key: str
    result: Any
    created_at: float
    ttl: float  # seconds
    agent_name: str
    hits: int = 0
    size_bytes: int = 0

    def is_expired(self) -> bool:
        return time.time() - self.created_at > self.ttl


class AgentCache:
    """
    Two-tier cache for agent responses:
    - L1: In-memory LRU cache (fast, small)
    - L2: Disk-based cache (slower, larger)
    """

    def __init__(
        self,
        memory_max_size: int = 200,
        disk_cache_dir: Optional[str] = None,
        default_ttl: float = 3600.0,  # 1 hour
    ):
        self.memory_max_size = memory_max_size
        self.default_ttl = default_ttl
        self._memory_cache: OrderedDict[str, CacheEntry] = OrderedDict()
        self._lock = threading.Lock()

        # Per-agent TTLs
        self._ttl_config: Dict[str, float] = {
            "bom": 1800.0,        # 30 min — BOM data changes infrequently
            "pcb": 3600.0,        # 1 hour — PCB analysis is expensive
            "test": 600.0,        # 10 min — test results may be re-run
            "knowledge": 300.0,   # 5 min — knowledge may need freshness
            "orchestrator": 120.0,  # 2 min — routing decisions should be fresh
        }

        # Disk cache
        if disk_cache_dir:
            self._disk_cache_dir = Path(disk_cache_dir)
            self._disk_cache_dir.mkdir(parents=True, exist_ok=True)
        else:
            from config import config
            self._disk_cache_dir = config.data_dir / "cache"
            self._disk_cache_dir.mkdir(parents=True, exist_ok=True)

        # Load disk cache stats
        self._disk_hits = 0
        self._memory_hits = 0
        self._misses = 0

    def _make_key(self, agent_name: str, messages: list, context: Optional[dict] = None) -> str:
        """Create a deterministic cache key from agent name + messages + context."""
        content = json.dumps({
            "agent": agent_name,
            "messages": messages,
            "context": context or {},
        }, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(content.encode('utf-8')).hexdigest()[:32]

    def _disk_path(self, key: str) -> Path:
        return self._disk_cache_dir / f"{key}.json"

    def get_ttl(self, agent_name: str) -> float:
        return self._ttl_config.get(agent_name, self.default_ttl)

    def get(self, agent_name: str, messages: list, context: Optional[dict] = None) -> Optional[Any]:
        """Get a cached result. Returns None on miss."""
        key = self._make_key(agent_name, messages, context)

        with self._lock:
            # Check L1 (memory)
            if key in self._memory_cache:
                entry = self._memory_cache[key]
                if not entry.is_expired():
                    entry.hits += 1
                    self._memory_hits += 1
                    # Move to end (LRU)
                    self._memory_cache.move_to_end(key)
                    return entry.result
                else:
                    del self._memory_cache[key]

        # Check L2 (disk)
        disk_path = self._disk_path(key)
        if disk_path.exists():
            try:
                with open(disk_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)

                created_at = data.get("created_at", 0)
                ttl = data.get("ttl", self.default_ttl)
                if time.time() - created_at <= ttl:
                    self._disk_hits += 1
                    # Promote to L1
                    entry = CacheEntry(
                        key=key,
                        result=data["result"],
                        created_at=created_at,
                        ttl=ttl,
                        agent_name=agent_name,
                        hits=1,
                        size_bytes=len(json.dumps(data)),
                    )
                    with self._lock:
                        self._memory_cache[key] = entry
                        self._evict_if_needed()
                    return entry.result
                else:
                    # Expired — clean up
                    disk_path.unlink(missing_ok=True)
            except Exception:
                disk_path.unlink(missing_ok=True)

        self._misses += 1
        return None

    def set(
        self,
        agent_name: str,
        messages: list,
        result: Any,
        context: Optional[dict] = None,
        ttl: Optional[float] = None,
    ):
        """Cache a result."""
        key = self._make_key(agent_name, messages, context)
        ttl = ttl or self.get_ttl(agent_name)

        result_json = json.dumps(result, ensure_ascii=False)
        entry = CacheEntry(
            key=key,
            result=result,
            created_at=time.time(),
            ttl=ttl,
            agent_name=agent_name,
            size_bytes=len(result_json),
        )

        # Store in L1
        with self._lock:
            self._memory_cache[key] = entry
            self._evict_if_needed()

        # Store in L2
        disk_path = self._disk_path(key)
        try:
            disk_data = {
                "key": key,
                "result": result,
                "created_at": entry.created_at,
                "ttl": ttl,
                "agent_name": agent_name,
            }
            with open(disk_path, 'w', encoding='utf-8') as f:
                json.dump(disk_data, f, ensure_ascii=False)
        except Exception:
            pass  # Disk cache is best-effort

    def _evict_if_needed(self):
        """Evict oldest entries if memory cache exceeds max size."""
        while len(self._memory_cache) > self.memory_max_size:
            self._memory_cache.popitem(last=False)  # Remove oldest

    def invalidate(self, agent_name: Optional[str] = None):
        """Invalidate cache entries. If agent_name is None, clear all."""
        with self._lock:
            if agent_name is None:
                self._memory_cache.clear()
                # Clean disk cache
                for f in self._disk_cache_dir.glob("*.json"):
                    f.unlink(missing_ok=True)
            else:
                # Remove matching entries from memory
                to_remove = [k for k, v in self._memory_cache.items() if v.agent_name == agent_name]
                for k in to_remove:
                    del self._memory_cache[k]

    def get_stats(self) -> Dict[str, Any]:
        """Get cache statistics."""
        total_hits = self._memory_hits + self._disk_hits
        total = total_hits + self._misses
        hit_rate = (total_hits / total * 100) if total > 0 else 0

        return {
            "memory_size": len(self._memory_cache),
            "memory_max_size": self.memory_max_size,
            "memory_hits": self._memory_hits,
            "disk_hits": self._disk_hits,
            "misses": self._misses,
            "hit_rate": round(hit_rate, 1),
            "disk_cache_count": len(list(self._disk_cache_dir.glob("*.json"))),
        }

    def clean_expired(self):
        """Clean expired entries from disk cache."""
        now = time.time()
        for f in self._disk_cache_dir.glob("*.json"):
            try:
                with open(f, 'r', encoding='utf-8') as fh:
                    data = json.load(fh)
                if now - data.get("created_at", 0) > data.get("ttl", self.default_ttl):
                    f.unlink(missing_ok=True)
            except Exception:
                f.unlink(missing_ok=True)


# Global cache instance
_agent_cache: Optional[AgentCache] = None


def get_agent_cache() -> AgentCache:
    global _agent_cache
    if _agent_cache is None:
        _agent_cache = AgentCache()
    return _agent_cache
