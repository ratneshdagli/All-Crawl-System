"""Safe config loader: reads config.yaml, ignores malformed or unreadable files."""
from pathlib import Path

_ROOT = Path(__file__).parent.parent.parent


def _load() -> dict:
    p = _ROOT / "config.yaml"
    if not p.exists():
        return {}
    try:
        raw = p.read_bytes().decode("utf-8", errors="replace")
        import yaml
        data = yaml.safe_load(raw)
        if not isinstance(data, dict):
            return {}
        return data
    except Exception:
        return {}


_cfg = _load()


def get(key: str, default=None):
    """Dot-separated key lookup: get('cache.page_ttl_s', 3600)"""
    parts = key.split(".")
    v = _cfg
    for part in parts:
        if not isinstance(v, dict):
            return default
        v = v.get(part)
        if v is None:
            return default
    return v
