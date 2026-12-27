"""Load config from config.yaml, with env-var overrides."""
import os
from pathlib import Path
import yaml

from acs import HOME as _ROOT
_DEFAULTS = {
    "server": {"host": "127.0.0.1", "port": 8900},
    "default_wait_ms": 2000,
    "total_budget_s": 150,
    "cache": {"page_ttl_s": 3600, "domain_memory_ttl_s": 86400, "neg_cache_ttl_s": 300},
    "camoufox": {"url": "http://localhost:9377", "bridge_host": "", "bridge_user": "", "bridge_key": "~/.ssh/id_ed25519"},
    "firecrawl": {"url": "https://api.firecrawl.dev", "api_key": ""},
    "mcp": {"host": "127.0.0.1", "port": 8901},
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = base.copy()
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _load() -> dict:
    cfg = dict(_DEFAULTS)
    yaml_path = _ROOT / "config.yaml"
    if yaml_path.exists():
        with open(yaml_path, encoding="utf-8") as f:
            file_cfg = yaml.safe_load(f) or {}
        cfg = _deep_merge(cfg, file_cfg)
    # env-var overrides
    for key, env in [
        ("CAMOUFOX_URL",        ("camoufox", "url")),
        ("PCBRIDGE_HOST",       ("camoufox", "bridge_host")),
        ("PCBRIDGE_USER",       ("camoufox", "bridge_user")),
        ("PCBRIDGE_KEY",        ("camoufox", "bridge_key")),
        ("FIRECRAWL_URL",       ("firecrawl", "url")),
        ("FIRECRAWL_API_KEY",   ("firecrawl", "api_key")),
        ("ACS_HOST",            ("server", "host")),
        ("ACS_PORT",            ("server", "port")),
    ]:
        val = os.environ.get(key)
        if val:
            d = cfg
            for part in env[:-1]: d = d[part]
            d[env[-1]] = val
    return cfg


cfg = _load()

# AI providers. With your own key in .env, ACS calls Groq / Gemini directly; without one it tries a local
# key gateway on 127.0.0.1:8795 (keeps keys out of ACS). GROQ_GATEWAY / GEMINI_GATEWAY override the address.
_GROQ_KEY = os.environ.get("GROQ_API_KEY", "")
_GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
GROQ_BASE = os.environ.get("GROQ_GATEWAY") or (
    "https://api.groq.com/openai/v1" if _GROQ_KEY else "http://127.0.0.1:8795/groq/acs/openai/v1")
GROQ_HEADERS = {"Authorization": f"Bearer {_GROQ_KEY or 'dummy'}"}
GROQ_MODEL = os.environ.get("ACS_GROQ_MODEL", "qwen/qwen3.8-27b")

# Any other provider with an OpenAI-compatible API takes the "groq" backend's place. It gets ACS_AI_API_KEY only,
# never the Groq key.
_AI_URL = os.environ.get("ACS_AI_BASE_URL", "").rstrip("/")
if _AI_URL:
    GROQ_BASE = _AI_URL
    GROQ_HEADERS = {"Authorization": f"Bearer {os.environ.get('ACS_AI_API_KEY') or 'dummy'}"}
    GROQ_MODEL = os.environ.get("ACS_AI_MODEL", "")
AI_NAME = "custom" if _AI_URL else "groq"     # what replies call that backend


def need_model(model: str) -> str:
    if not model:
        raise RuntimeError("Set ACS_AI_MODEL in .env to a model name your ACS_AI_BASE_URL provider offers")
    return model

# Which model the AI tools use when the caller does not say: your API key if you set one, else your Claude Code plan.
from acs.utils import claude_cli
DEFAULT_AI = os.environ.get("ACS_AI_BACKEND") or (
    "groq" if _AI_URL or _GROQ_KEY else "gemini" if _GEMINI_KEY else "claude" if claude_cli.available() else "groq")
GEMINI_BASE = os.environ.get("GEMINI_GATEWAY") or (
    "https://generativelanguage.googleapis.com/v1beta" if _GEMINI_KEY else "http://127.0.0.1:8795/gemini/acs/v1beta")
GEMINI_HEADERS = {"x-goog-api-key": _GEMINI_KEY} if _GEMINI_KEY else {}
