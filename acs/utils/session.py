"""Per-domain cookie jars in SQLite, with several rotating profiles per domain.

Browser layers save cookies after a clean (non-challenge) load and reload them next
time, so cf_clearance / session cookies skip the challenge. A profile that gets
blocked collects a fail; after MAX_FAILS it is skipped and the next profile is used.
"""
import json
import os
import sqlite3
import time
import urllib.parse
from pathlib import Path
from typing import List, Optional, Tuple

DB_PATH = Path(os.environ.get("ACS_DB", Path(__file__).parent.parent.parent / "data" / "acs.db"))
MAX_PROFILES = 3
MAX_FAILS = 3


def _db() -> sqlite3.Connection:
    # ponytail: sync sqlite on the event loop; calls are sub-ms. Move to a thread if jars grow huge.
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.execute("""CREATE TABLE IF NOT EXISTS jars (
        domain TEXT, profile INTEGER, cookies TEXT, fails INTEGER DEFAULT 0, updated REAL,
        PRIMARY KEY (domain, profile))""")
    return con


def domain_of(url: str) -> str:
    host = (urllib.parse.urlparse(url).hostname or url).lower()
    return host[4:] if host.startswith("www.") else host


def load(domain: str) -> Tuple[Optional[int], List[dict]]:
    """Best healthy profile for the domain: (profile_id, playwright-style cookie list)."""
    with _db() as con:
        row = con.execute(
            "SELECT profile, cookies FROM jars WHERE domain=? AND fails<? "
            "ORDER BY fails, updated DESC LIMIT 1", (domain, MAX_FAILS)).fetchone()
    return (row[0], json.loads(row[1])) if row else (None, [])


def save(domain: str, cookies: List[dict], profile: Optional[int] = None) -> int:
    """Update an existing profile, or create a new one (keeps the newest MAX_PROFILES)."""
    if not cookies:
        return profile or 0
    with _db() as con:
        if profile is None:
            profile = (con.execute("SELECT COALESCE(MAX(profile), 0) + 1 FROM jars WHERE domain=?",
                                   (domain,)).fetchone()[0])
        con.execute("INSERT OR REPLACE INTO jars VALUES (?, ?, ?, 0, ?)",
                    (domain, profile, json.dumps(cookies), time.time()))
        con.execute("""DELETE FROM jars WHERE domain=? AND profile NOT IN (
            SELECT profile FROM jars WHERE domain=? ORDER BY updated DESC LIMIT ?)""",
                    (domain, domain, MAX_PROFILES))
    return profile


def mark_bad(domain: str, profile: Optional[int]) -> None:
    if profile is None:
        return
    with _db() as con:
        con.execute("UPDATE jars SET fails=fails+1 WHERE domain=? AND profile=?", (domain, profile))


def clear(domain: str) -> int:
    if not domain or not domain.strip():
        raise ValueError("domain must not be empty")
    with _db() as con:
        return con.execute("DELETE FROM jars WHERE domain=?", (domain,)).rowcount


def list_domains() -> list:
    """All domains that have saved cookie profiles, newest first."""
    with _db() as con:
        rows = con.execute(
            "SELECT domain, COUNT(*) AS profiles, MAX(updated) AS last_updated "
            "FROM jars GROUP BY domain ORDER BY last_updated DESC"
        ).fetchall()
    return [{"domain": r[0], "profiles": r[1], "last_updated": r[2]} for r in rows]


def as_dict(cookies: List[dict]) -> dict:
    """Flatten to {name: value} for curl_cffi / httpx."""
    return {c["name"]: c["value"] for c in cookies if "name" in c and "value" in c}
