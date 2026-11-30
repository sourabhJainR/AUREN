#!/usr/bin/env python3
"""Content-addressed context pages with optional strict cache isolation.

The legacy process-local API remains available. Security-sensitive reuse must
use the scoped API, which binds every read/write to tenant, privacy and source
revision identity. This cache is not a persistent or distributed cache.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Iterable, Mapping


@dataclass(frozen=True, slots=True)
class ContextPage:
    page_id: str
    kind: str
    text: str
    digest: str
    stable: bool = False
    scope_digest: str = ""


@dataclass(frozen=True, slots=True)
class ContextCacheScope:
    """Complete identity boundary for safe context reuse.

    Use a non-authenticated local namespace for standalone local runs when no
    account identity exists. Never reuse that namespace for remote tenants.
    """

    tenant_id: str
    privacy_scope: str
    context_revision: str
    model_revision: str
    tool_revision: str
    policy_revision: str
    repository_revision: str
    rubric_revision: str

    def __post_init__(self) -> None:
        for name in self.__dataclass_fields__:
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} is required for scoped cache access")

    @property
    def digest(self) -> str:
        payload = json.dumps(
            {name: getattr(self, name) for name in self.__dataclass_fields__},
            sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()


class ContextPageCache:
    """Deterministic cache; optional SQLite persistence is local and scoped-only."""

    def __init__(
        self, page_chars: int = 1800, *, persistence_path: str | Path | None = None,
        max_persisted_pages: int = 5000,
    ) -> None:
        if type(max_persisted_pages) is not int or not 1 <= max_persisted_pages <= 100000:
            raise ValueError("max_persisted_pages must be between 1 and 100000")
        self.page_chars = max(256, int(page_chars))
        self.max_persisted_pages = max_persisted_pages
        self._persistence_path = (
            Path(persistence_path).expanduser().resolve() if persistence_path is not None else None
        )
        self._pages: dict[str, ContextPage] = {}
        self.hits = 0
        self.misses = 0
        if self._persistence_path is not None:
            self._prepare_store()
            self._load_scoped_pages()

    @staticmethod
    def _digest(kind: str, text: str, stable: bool) -> str:
        payload = f"{kind}\0{int(stable)}\0{text}".encode("utf-8")
        return hashlib.sha256(payload).hexdigest()[:16]

    @staticmethod
    def _scoped_key(scope_digest: str, content_digest: str) -> str:
        return hashlib.sha256(f"{scope_digest}\0{content_digest}".encode("utf-8")).hexdigest()

    def _connect(self):
        if self._persistence_path is None:
            raise RuntimeError("persistent cache store is not configured")
        db = sqlite3.connect(self._persistence_path, timeout=5.0)
        db.execute("PRAGMA busy_timeout=5000")
        db.execute("PRAGMA synchronous=FULL")
        return db

    def _prepare_store(self) -> None:
        path = self._persistence_path
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            try:
                path.parent.chmod(0o700)
            except OSError:
                pass
        with closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                "CREATE TABLE IF NOT EXISTS scoped_pages ("
                "cache_key TEXT PRIMARY KEY, scope_digest TEXT NOT NULL, "
                "page_id TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL, "
                "digest TEXT NOT NULL, stable INTEGER NOT NULL, "
                "created_at REAL NOT NULL, last_accessed REAL NOT NULL)"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS scoped_pages_scope_kind "
                "ON scoped_pages(scope_digest, kind, last_accessed)"
            )
            db.commit()
        if os.name != "nt" and path.exists():
            try:
                path.chmod(0o600)
            except OSError:
                pass

    @staticmethod
    def _row_to_page(row) -> tuple[str, ContextPage]:
        key, scope_digest, page_id, kind, text, digest, stable = row
        return key, ContextPage(page_id, kind, text, digest, bool(stable), scope_digest)

    def _prune_store(self):
        if self._persistence_path is None:
            return []
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "DELETE FROM scoped_pages WHERE cache_key NOT IN ("
                "SELECT cache_key FROM scoped_pages ORDER BY last_accessed DESC, created_at DESC LIMIT ?)",
                (self.max_persisted_pages,),
            )
            rows = db.execute(
                "SELECT cache_key, scope_digest, page_id, kind, text, digest, stable "
                "FROM scoped_pages ORDER BY last_accessed DESC, created_at DESC"
            ).fetchall()
            db.commit()
        return rows

    def _load_scoped_pages(self) -> None:
        for row in self._prune_store():
            key, page = self._row_to_page(row)
            self._pages[key] = page

    def _load_scoped_page(self, cache_key: str) -> ContextPage | None:
        if self._persistence_path is None:
            return None
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT cache_key, scope_digest, page_id, kind, text, digest, stable "
                "FROM scoped_pages WHERE cache_key=?",
                (cache_key,),
            ).fetchone()
        return self._row_to_page(row)[1] if row else None

    def _refresh_scope(self, scope_digest: str, kind: str) -> None:
        if self._persistence_path is None:
            return
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT cache_key, scope_digest, page_id, kind, text, digest, stable "
                "FROM scoped_pages WHERE scope_digest=? AND kind=? ORDER BY last_accessed DESC",
                (scope_digest, kind),
            ).fetchall()
        keys = set()
        for row in rows:
            key, page = self._row_to_page(row)
            keys.add(key)
            self._pages[key] = page
        for key, page in list(self._pages.items()):
            if page.scope_digest == scope_digest and page.kind == kind and key not in keys:
                del self._pages[key]

    def _touch_scoped(self, cache_keys: Iterable[str]) -> int:
        keys = tuple(dict.fromkeys(cache_keys))
        if not keys or self._persistence_path is None:
            return 0
        now = time.time()
        with closing(self._connect()) as db:
            cursor = db.executemany(
                "UPDATE scoped_pages SET last_accessed=? WHERE cache_key=?",
                [(now, key) for key in keys],
            )
            db.commit()
        return cursor.rowcount

        keys = tuple(dict.fromkeys(cache_keys))
        if not keys or self._persistence_path is None:
            return
        now = time.time()
        with closing(self._connect()) as db:
            db.executemany(
                "UPDATE scoped_pages SET last_accessed=? WHERE cache_key=?",
                [(now, key) for key in keys],
            )
            db.commit()

    def _persist_scoped_page(self, cache_key: str, page: ContextPage) -> set[str]:
        if self._persistence_path is None:
            return set()
        now = time.time()
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT OR IGNORE INTO scoped_pages "
                "(cache_key, scope_digest, page_id, kind, text, digest, stable, created_at, last_accessed) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    cache_key, page.scope_digest, page.page_id, page.kind, page.text,
                    page.digest, int(page.stable), now, now,
                ),
            )
            row = db.execute(
                "SELECT scope_digest, page_id, kind, text, digest, stable "
                "FROM scoped_pages WHERE cache_key=?",
                (cache_key,),
            ).fetchone()
            expected = (
                page.scope_digest, page.page_id, page.kind, page.text, page.digest, int(page.stable),
            )
            if row != expected:
                db.rollback()
                raise RuntimeError("persistent cache key collision or conflicting stored page")
            db.execute("UPDATE scoped_pages SET last_accessed=? WHERE cache_key=?", (now, cache_key))
            db.execute(
                "DELETE FROM scoped_pages WHERE cache_key NOT IN ("
                "SELECT cache_key FROM scoped_pages ORDER BY last_accessed DESC, created_at DESC LIMIT ?)",
                (self.max_persisted_pages,),
            )
            remaining = {row[0] for row in db.execute("SELECT cache_key FROM scoped_pages").fetchall()}
            db.commit()
        return remaining

    def _prune_memory(self, remaining_keys: set[str]) -> None:
        for key, page in list(self._pages.items()):
            if page.scope_digest and key not in remaining_keys:
                del self._pages[key]

    def put(self, kind: str, text: str, *, stable: bool = False) -> ContextPage:
        value = text.strip()
        digest = self._digest(kind, value, stable)
        existing = self._pages.get(digest)
        if existing is not None:
            self.hits += 1
            return existing
        self.misses += 1
        page = ContextPage(f"{kind}:{digest}", kind, value, digest, stable)
        self._pages[digest] = page
        return page

    def put_scoped(
        self, scope: ContextCacheScope, kind: str, text: str, *, stable: bool = False,
    ) -> ContextPage:
        """Write scoped pages; persist only when an opt-in local store is configured."""
        if not isinstance(scope, ContextCacheScope):
            raise TypeError("scoped cache writes require ContextCacheScope")
        value = text.strip()
        content_digest = self._digest(kind, value, stable)
        key = self._scoped_key(scope.digest, content_digest)
        existing = self._pages.get(key)
        if existing is None and self._persistence_path is not None:
            existing = self._load_scoped_page(key)
            if existing is not None:
                self._pages[key] = existing
        if existing is not None:
            if (
                existing.scope_digest != scope.digest or existing.kind != kind
                or existing.digest != content_digest or existing.text != value
                or existing.stable != stable
            ):
                raise RuntimeError("scoped cache key collision; refusing reuse")
            self.hits += 1
            if self._persistence_path is not None and self._touch_scoped((key,)) == 0:
                # Another process may have invalidated this page while it remained
                # in our memory cache. Reinsert it so a successful put is durable.
                remaining = self._persist_scoped_page(key, existing)
                self._prune_memory(remaining)
            return existing
        self.misses += 1
        page = ContextPage(
            f"scope:{scope.digest[:16]}:{kind}:{content_digest}",
            kind, value, content_digest, stable, scope.digest,
        )
        if self._persistence_path is not None:
            remaining = self._persist_scoped_page(key, page)
            self._prune_memory(remaining)
        self._pages[key] = page
        return page

    def search_scoped(
        self, scope: ContextCacheScope, kind: str, query: str, *,
        budget_chars: int = 8_000,
    ) -> list[ContextPage]:
        """Read only pages matching the exact tenant/privacy/revision boundary."""
        if not isinstance(scope, ContextCacheScope):
            raise TypeError("scoped cache reads require ContextCacheScope")
        if budget_chars < 1:
            raise ValueError("budget_chars must be positive")
        self._refresh_scope(scope.digest, kind)
        terms = {term.casefold() for term in query.split() if len(term) > 1}
        pages = [
            page for page in self._pages.values()
            if page.scope_digest == scope.digest and page.kind == kind
        ]
        if terms:
            pages = [page for page in pages if terms.intersection(
                {term.casefold() for term in page.text.split()}
            )]
            pages.sort(key=lambda page: (
                len(terms.intersection({term.casefold() for term in page.text.split()})),
                page.stable,
            ), reverse=True)
        selected = self.select(pages, budget_chars)
        self.hits += len(selected)
        if not selected:
            self.misses += 1
        else:
            self._touch_scoped(self._scoped_key(scope.digest, page.digest) for page in selected)
        return selected

    def invalidate_scoped(self, scope: ContextCacheScope, *, kind: str | None = None) -> int:
        """Evict only the exact scope, optionally limited to one content domain."""
        if not isinstance(scope, ContextCacheScope):
            raise TypeError("scoped invalidation requires ContextCacheScope")
        removed = 0
        for key, page in list(self._pages.items()):
            if page.scope_digest == scope.digest and (kind is None or page.kind == kind):
                del self._pages[key]
                removed += 1
        if self._persistence_path is not None:
            with closing(self._connect()) as db:
                query = "DELETE FROM scoped_pages WHERE scope_digest=?"
                args: tuple[Any, ...] = (scope.digest,)
                if kind is not None:
                    query += " AND kind=?"
                    args = (scope.digest, kind)
                cursor = db.execute(query, args)
                persisted_removed = cursor.rowcount
                db.commit()
            removed = max(removed, persisted_removed)
        return removed

    def page(self, kind: str, text: str, *, stable: bool = False) -> ContextPage:
        return self.put(kind, text, stable=stable)

    def paginate(
        self, kind: str, text: str, *, stable: bool = False, replace: bool = False,
    ) -> list[ContextPage]:
        value = text.strip()
        if not value:
            if replace:
                self.invalidate(kind)
            return []
        chunks = [value[i : i + self.page_chars] for i in range(0, len(value), self.page_chars)]
        if replace:
            keep_digests = {self._digest(kind, chunk.strip(), stable) for chunk in chunks}
            for digest, page in list(self._pages.items()):
                if page.kind == kind and not page.scope_digest and digest not in keep_digests:
                    del self._pages[digest]
        return [self.put(kind, chunk, stable=stable) for chunk in chunks]

    def invalidate(self, kind: str, *, keep_page_ids: set[str] | None = None) -> int:
        """Remove legacy unscoped pages for one content domain."""
        keep = keep_page_ids or set()
        removed = 0
        for digest, page in list(self._pages.items()):
            if page.kind == kind and not page.scope_digest and page.page_id not in keep:
                del self._pages[digest]
                removed += 1
        return removed

    def search(self, kind: str, query: str, *, budget_chars: int = 8_000) -> list[ContextPage]:
        """Return legacy unscoped pages only; scoped pages are never visible here."""
        if budget_chars < 1:
            raise ValueError("budget_chars must be positive")
        terms = {term.casefold() for term in query.split() if len(term) > 1}
        pages = [
            page for page in self._pages.values()
            if page.kind == kind and not page.scope_digest
        ]
        if terms:
            pages = [page for page in pages if terms.intersection(
                {term.casefold() for term in page.text.split()}
            )]
            pages.sort(key=lambda page: (
                len(terms.intersection({term.casefold() for term in page.text.split()})),
                page.stable,
            ), reverse=True)
        selected = self.select(pages, budget_chars)
        self.hits += len(selected)
        if not selected:
            self.misses += 1
        return selected

    @staticmethod
    def select(pages: Iterable[ContextPage], budget_chars: int) -> list[ContextPage]:
        selected: list[ContextPage] = []
        used = 0
        for page in pages:
            size = len(page.text) + 1
            if used + size > max(0, int(budget_chars)):
                continue
            selected.append(page)
            used += size
        return selected

    def stats(self) -> dict[str, int | float]:
        total = self.hits + self.misses
        return {
            "pages": len(self._pages),
            "scoped_pages": sum(bool(page.scope_digest) for page in self._pages.values()),
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": round(self.hits / total, 4) if total else 0.0,
            "page_chars": self.page_chars,
        }


__all__ = ["ContextCacheScope", "ContextPage", "ContextPageCache"]
