import json
import os
import subprocess
import sys

SHOW = ("import acs, json; from acs import config as c; "
        "print(json.dumps([c.GROQ_BASE, c.GROQ_HEADERS['Authorization'], c.GROQ_MODEL, c.DEFAULT_AI]))")


def _config(**env):
    clean = {k: "" for k in ("GROQ_API_KEY", "GEMINI_API_KEY", "GROQ_GATEWAY", "ACS_AI_BACKEND",
                             "ACS_AI_BASE_URL", "ACS_AI_API_KEY", "ACS_AI_MODEL")}
    r = subprocess.run([sys.executable, "-c", SHOW], env={**os.environ, **clean, **env},
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_any_openai_compatible_provider():
    assert _config(ACS_AI_BASE_URL="https://llm.example.com/v1/", ACS_AI_API_KEY="k", ACS_AI_MODEL="m") == [
        "https://llm.example.com/v1", "Bearer k", "m", "groq"]


def test_the_groq_key_never_goes_to_another_provider():
    assert _config(ACS_AI_BASE_URL="http://127.0.0.1:1/v1", GROQ_API_KEY="secret")[1] == "Bearer dummy"


def test_a_missing_model_name_says_what_to_set():
    import pytest
    from acs import config
    with pytest.raises(RuntimeError, match="ACS_AI_MODEL"):
        config.need_model("")
