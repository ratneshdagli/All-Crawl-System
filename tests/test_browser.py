"""Offline checks for browser(): guards, step shaping, batching, logging. The extension is replaced by a fake."""
import asyncio
import base64
import io

import pytest

from acs import browser
from acs.utils import netguard


class Fake:
    """Stands in for the extension: records every command and answers from a script."""

    def __init__(self, replies=None):
        self.calls, self.replies = [], replies or {}

    async def __call__(self, cmd, args, wait=40):
        self.calls.append((cmd, args))
        r = self.replies.get(cmd, {"ok": True, "tab": 7, "url": "https://example.com/", "title": "Example"})
        return r(args) if callable(r) else dict(r)


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(browser, "bridge", f)

    async def public_only(url):
        return None if "127.0.0.1" not in url and "localhost" not in url else "Blocked private/local address"
    monkeypatch.setattr(netguard, "private_host_reason", public_only)

    async def resolves(host):
        return host != "ghost.invalid"
    monkeypatch.setattr(browser, "_resolves", resolves)
    browser._PRIVATE_OK.clear()
    return f


def run(action, **p):
    return asyncio.run(browser.run(action, p))


def test_public_endpoint_refuses_everything(monkeypatch, fake):
    monkeypatch.setenv("ACS_PUBLIC", "1")
    r = run("open", url="https://example.com")
    assert r["ok"] is False and "public endpoint" in r["error"] and not fake.calls


def test_open_checks_the_address(fake):
    assert run("open", url="http://127.0.0.1:8900/health", see=False)["ok"] is False
    assert run("open", url="file:///C:/x", see=False)["ok"] is False
    assert not fake.calls
    assert run("open", url="http://localhost:3000", allow_private=True, see=False)["ok"] is True
    assert fake.calls[0][0] == "open"


def test_redirect_to_a_private_address_closes_the_tab(fake):
    fake.replies["open"] = {"ok": True, "tab": 9, "url": "http://127.0.0.1:8900/logs", "title": "x"}
    r = run("open", url="https://example.com", see=False)
    assert r["ok"] is False and "private" in r["error"]
    assert ("close", {"tab": 9}) in fake.calls


def test_a_page_opened_on_purpose_is_not_closed_by_later_actions(fake):
    fake.replies["open"] = {"ok": True, "tab": 11, "url": "http://127.0.0.1:8801/", "title": "dev"}
    fake.replies["act"] = {"ok": True, "tab": 11, "url": "http://127.0.0.1:8801/next", "navigated": True}
    assert run("open", url="http://127.0.0.1:8801/", allow_private=True, see=False)["ok"] is True
    assert run("click", target="e1", see=False)["ok"] is True                  # same tab, still allowed
    assert not any(c == "close" for c, _ in fake.calls)
    fake.replies["act"] = {"ok": True, "tab": 13, "url": "http://127.0.0.1:9/", "navigated": True}
    r = run("click", target="e1", tab=13, see=False)                            # a click that LANDS on a private page
    assert r["ok"] is False and ("close", {"tab": 13}) in fake.calls
    run("close", tab=11, see=False)                                             # closing forgets the permission
    fake.replies["close"] = {"ok": True, "closed": [11]}
    run("close", tab=11)
    assert 11 not in browser._PRIVATE_OK


def test_a_page_that_moves_itself_onto_a_private_address_is_caught_on_every_action(fake):
    fake.replies["text"] = {"ok": True, "tab": 5, "url": "http://127.0.0.1:8900/logs", "text": "secret"}
    r = run("text")
    assert r["ok"] is False and "private" in r["error"] and ("close", {"tab": 5}) in fake.calls
    fake.replies["act"] = {"ok": True, "tab": 5, "url": "https://example.com/", "opened_tab": 6}
    fake.replies["tabs"] = {"ok": True, "tabs": [{"tab": 6, "url": "http://192.168.1.1/admin"}]}
    r = run("click", target="e1", see=False)                                    # target=_blank onto the router page
    assert r["ok"] is False and ("close", {"tab": 6}) in fake.calls


def test_adopting_a_private_tab_needs_allow_private(fake):
    fake.replies["use"] = {"ok": True, "tab": 12, "url": "http://localhost:8700/", "adopted": True}
    r = run("use", tab=12)
    assert r["ok"] is False and "allow_private" in r["error"]
    assert run("use", tab=12, allow_private=True)["ok"] is True
    assert 12 in browser._PRIVATE_OK


def test_odd_spellings_of_localhost_are_refused(fake):
    for u in ("http://foo.localhost:8900/", "http://localhost./", "http://127.1/", "http://0x7f000001/",
              "http://2130706433/", "http://0177.0.0.1/", "http://169.254.169.254/", "http://ghost.invalid/"):
        r = run("open", url=u, see=False)
        assert r["ok"] is False, u
    assert not fake.calls


def test_click_needs_a_target_and_refs_pass_through(fake):
    assert "needs a target" in run("click")["error"]
    run("click", target="e12", see=False)
    cmd, a = fake.calls[-1]
    assert cmd == "act" and a["kind"] == "click" and a["target"] == "e12"
    run("click", x=10, y=20, see=False)
    assert fake.calls[-1][1]["target"] == {"x": 10, "y": 20}


def test_every_change_returns_what_changed(fake):
    fake.replies["act"] = {"ok": True, "tab": 7, "url": "https://example.com/", "navigated": False, "did": "clicked"}
    fake.replies["snapshot"] = {"ok": True, "diff": {"added": ['[e5] button "Next"'], "removed": []}, "refs": 5}
    r = run("click", target="e1")
    assert r["diff"]["added"] and fake.calls[-1] == ("snapshot", {"tab": 7, "mode": "interactive", "max_chars": 6000, "diff": True})
    fake.replies["act"] = {"ok": True, "tab": 7, "navigated": True}
    fake.replies["snapshot"] = {"ok": True, "tree": '[e1] link "Home"', "refs": 1}
    r = run("click", target="e1")
    assert r["tree"] and fake.calls[-1][1]["diff"] is False          # a new page: the full tree, not a diff
    n = len(fake.calls)
    run("click", target="e1", see=False)
    assert len(fake.calls) == n + 1                                   # see=False: no extra round trip


def test_typing_into_sensitive_fields_is_the_owners_job(monkeypatch, fake):
    run("type", target="e2", text="hello", see=False)
    assert fake.calls[-1][1]["allow_sensitive"] is False
    monkeypatch.setenv("ACS_BROWSER_ALLOW_SENSITIVE", "1")
    run("fill", target="e2", text="hello", see=False)
    assert fake.calls[-1][1]["allow_sensitive"] is True
    assert "needs text" in run("type", target="e2")["error"]


def test_eval_is_off_until_the_owner_turns_it_on(monkeypatch, fake):
    monkeypatch.delenv("ACS_BROWSER_EVAL", raising=False)
    assert "switched off" in run("eval", js="1+1")["error"] and not fake.calls
    monkeypatch.setenv("ACS_BROWSER_EVAL", "1")
    assert run("eval", js="1+1")["ok"] is True
    assert "needs js" in run("eval")["error"]


def test_upload_refuses_secrets_and_acs_files(tmp_path, monkeypatch, fake):
    monkeypatch.setenv("ACS_UPLOAD_DIRS", str(tmp_path))
    ok = tmp_path / "resume.pdf"
    ok.write_bytes(b"%PDF")
    r = run("upload", target="e3", files=[str(ok)], see=False)
    assert r["ok"] is True and fake.calls[-1][1]["files"] == [str(ok.resolve())]
    bad = [".env", ".credentials.json", ".git-credentials", "logins.json", "key4.db", "ConsoleHost_history.txt",
           "id_rsa", "cookies.sqlite", "my_secret_notes.txt", "hosts.yml", "acs.db"]
    for name in bad:
        f = tmp_path / name
        f.write_text("x")
        r = run("upload", target="e3", files=[str(f)])
        assert r["ok"] is False and "Refused" in r["error"], name
    for f in (browser.ROOT / "README.md", browser.ROOT / "extension" / "acs_token.js", browser.ROOT / "data" / "acs.db"):
        monkeypatch.setenv("ACS_UPLOAD_DIRS", str(f.parent))
        assert run("upload", target="e3", files=[str(f)])["ok"] is False, f   # ACS's own files, even if the folder is allowed
    monkeypatch.setenv("ACS_UPLOAD_DIRS", str(tmp_path))
    assert "not found" in run("upload", target="e3", files=[str(tmp_path / "nope.pdf")])["error"].lower()
    assert "absolute" in run("upload", target="e3", files=["resume.pdf"])["error"]
    assert "not a file" in run("upload", target="e3", files=[str(tmp_path)])["error"]
    assert "Network-share" in run("upload", target="e3", files=[r"\\evil.example\share\a.pdf"])["error"]
    monkeypatch.setenv("ACS_UPLOAD_DIRS", str(tmp_path / "elsewhere"))
    assert "outside the folders" in run("upload", target="e3", files=[str(ok)])["error"]
    monkeypatch.delenv("ACS_UPLOAD_DIRS")                                         # default: only the owner's document folders
    assert run("upload", target="e3", files=[str(ok)])["ok"] is False             # a temp folder is neither


def test_steps_stop_at_the_first_failure(fake):
    fake.replies["act"] = lambda a: {"ok": False, "error": "no element matches"} if a["target"] == "e9" else {"ok": True, "tab": 7}
    r = run("steps", steps=[{"action": "click", "target": "e1"}, {"action": "click", "target": "e9"},
                            {"action": "click", "target": "e2"}], see=False)
    assert r["ok"] is False and r["failed_step"] == 2 and len(r["results"]) == 2
    assert "Step 2" in r["error"]


def test_steps_only_look_at_the_page_once_at_the_end(fake):
    fake.replies["snapshot"] = {"ok": True, "tree": "[e1] link", "refs": 1}
    run("steps", steps=[{"action": "open", "url": "https://example.com"}, {"action": "click", "target": "e1"},
                        {"action": "key", "key": "Enter"}])
    assert [c for c, _ in fake.calls].count("snapshot") == 1


def test_close_only_forces_when_asked(fake):
    run("close", tab=5)
    run("close", tab=5, force=True)
    assert [a["force"] for c, a, *_ in fake.calls if c == "close"] == [False, True]


def test_unknown_action_lists_the_valid_ones(fake):
    r = run("teleport")
    assert r["ok"] is False and "snapshot" in r["error"]


def test_extension_errors_pass_through_with_the_tab(fake):
    fake.replies["act"] = {"ok": False, "error": 'refused (this control submits a form: use act kind="submit")',
                           "tab": 7}
    r = run("click", target="e4")
    assert r == {"ok": False, "error": fake.replies["act"]["error"], "tab": 7}


def test_recording_becomes_a_gif(tmp_path, monkeypatch, fake):
    from PIL import Image
    monkeypatch.setattr(browser, "ROOT", tmp_path)
    frames = []
    for c in ("red", "blue"):
        buf = io.BytesIO()
        Image.new("RGB", (40, 30), c).save(buf, "JPEG")
        frames.append(base64.b64encode(buf.getvalue()).decode())
    fake.replies["record"] = {"ok": True, "frames": frames, "count": 2}
    r = run("record_stop")
    assert r["ok"] and r["frames"] == 2 and r["gif"].endswith(".gif") and (tmp_path / "data" / "recordings").exists()


def test_typed_text_and_javascript_stay_out_of_the_log(monkeypatch):
    from acs.utils import failure_log
    seen = []
    monkeypatch.setattr(failure_log, "op", lambda event, **f: seen.append((event, f)))

    async def ok():
        return {}
    asyncio.run(failure_log.logged_call("browser", {"action": "type", "text": "hunter2", "js": "alert(1)",
                                                    "steps": [{"action": "fill", "text": "secret!"}]}, ok))
    logged = str(seen[0][1]["args"])
    assert "hunter2" not in logged and "alert(1)" not in logged and "secret!" not in logged
    assert "<7 chars>" in logged


def test_rest_route_needs_the_token_and_not_public(monkeypatch):
    from fastapi.testclient import TestClient
    from acs import server
    from acs.layers import chrome_layer

    async def fake_call(op, wait, **a):
        return {"ok": True, "op": op, **a}
    monkeypatch.setattr(server._chrome.bridge, "call", fake_call)
    c = TestClient(server.app)
    body = {"cmd": "tabs", "args": {"scope": "acs"}}
    assert c.post("/ext/browser", json=body).status_code == 403
    r = c.post("/ext/browser", json=body, headers={"x-acs-token": chrome_layer.token()})
    assert r.status_code == 200 and r.json()["cmd"] == "tabs" and r.json()["op"] == "browser"
    monkeypatch.setenv("ACS_PUBLIC", "1")
    assert c.post("/ext/browser", json=body, headers={"x-acs-token": chrome_layer.token()}).status_code == 403


def test_replies_leave_out_what_the_caller_already_knows_and_fast_reaches_the_extension(fake):
    fake.replies["open"] = {"ok": True, "tab": 41, "url": "https://example.com/a", "title": "A", "status": 200, "loaded": True}
    fake.replies["act"] = {"ok": True, "tab": 41, "url": "https://example.com/a", "title": "A", "did": "clicked x",
                           "navigated": False, "input": "real", "target": {"ref": "e1"}}
    assert run("open", url="https://example.com/a", see=False) == {"ok": True, "tab": 41, "url": "https://example.com/a",
                                                                    "title": "A"}
    assert run("click", target="e1", tab=41, see=False, fast=True) == {"ok": True, "tab": 41, "did": "clicked x"}
    assert fake.calls[-1][1]["fast"] is True
    fake.replies["act"] = {**fake.replies["act"], "url": "https://example.com/b", "input": "synthetic"}
    r = run("click", target="e1", tab=41, see=False)                 # the page changed, a fallback was used: both said
    assert r["url"] == "https://example.com/b" and r["input"] == "synthetic" and "fast" not in fake.calls[-1][1]
