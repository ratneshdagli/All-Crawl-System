"""Offline self-checks (no network, no Chrome). Live validation lives in bench.py.
Run: python -m pytest own_stack/test_own_stack.py -q
"""
import asyncio
import os
import time

from own_stack.fingerprint import generate, installed_chrome_major
from own_stack import stealth_js, crawl, cookies, net
from own_stack.engine import Engine, _parse_proxy


def _run(coro):
    return asyncio.run(coro)


def test_fingerprint_stable_per_seed():
    assert generate("a.com") == generate("a.com")           # stable per domain
    assert generate("a.com") != generate("b.com")           # differs across domains


def test_fingerprint_coherence():
    fp = generate("x.com")
    assert "Windows NT" in fp.user_agent and fp.platform == "Win32"
    assert "D3D11" in fp.webgl_renderer                     # Windows UA -> D3D11 ANGLE, not llvmpipe
    assert "llvmpipe" not in fp.webgl_renderer.lower()
    assert str(fp.chrome_major) in fp.user_agent
    assert fp.client_hints()["brands"][1]["version"] == str(fp.chrome_major)
    assert fp.avail_h <= fp.screen_h and fp.viewport_h < fp.screen_h
    assert installed_chrome_major() >= 100


def test_geo_coherence():
    de = generate("x", geo="DE")
    assert de.timezone == "Europe/Berlin" and de.locale == "de-DE" and de.languages[0] == "de-DE"


def test_stealth_js_default_injects_nothing():
    # Default mode is the real browser + launch flags + CDP Emulation, not JS overrides. Any
    # override is redundant and the Proxy to hide it is itself the tell (rebrowser nativeTampering).
    # Verified live: sannysoft 23/0, rebrowser 16/16 applicable, deviceandbrowserinfo -> human.
    assert stealth_js.build(generate("x.com")) == ""


def test_stealth_js_noise_mode_spoofs():
    js = stealth_js.build(generate("x.com"), noise=True)
    assert "getParameter" in js and "getImageData" in js and "getChannelData" in js


def test_parse_proxy():
    from own_stack.engine import _parse_proxy
    assert _parse_proxy("1.2.3.4:8080") == ("1.2.3.4:8080", None, None)
    assert _parse_proxy("http://1.2.3.4:8080") == ("http://1.2.3.4:8080", None, None)
    assert _parse_proxy("http://user:pass@1.2.3.4:8080") == ("http://1.2.3.4:8080", "user", "pass")
    assert _parse_proxy("user:pass@host:3128") == ("host:3128", "user", "pass")
    # password may contain '@' and ':' — split creds off the LAST '@', user off the FIRST ':'
    assert _parse_proxy("socks5://u:p@s:w@h:1080") == ("socks5://h:1080", "u", "p@s:w")


def test_hidden_mode_flags():
    from own_stack.engine import Engine
    fp = generate("x.com")
    headless = Engine(fingerprint=fp)._flags(9999)
    assert "--headless=new" in headless and not any("window-position" in f for f in headless)
    hidden = Engine(fingerprint=fp, hidden=True)._flags(9999)
    assert "--headless=new" not in hidden                      # real, non-headless browser
    assert "--window-position=-32000,-32000" in hidden         # parked off-screen
    assert "--mute-audio" in hidden                            # standing no-sound rule


def test_block_and_shell_detection():
    assert crawl.is_blocked("<title>Just a moment...</title>", 200)
    assert crawl.is_blocked("x", 403)
    assert not crawl.is_blocked("<html><body>" + "real content " * 2000 + "</body></html>", 200)
    assert crawl.needs_render('<html><body><div id="root"></div></body></html>')
    assert not crawl.needs_render("<html><body>" + "words " * 300 + "</body></html>")


def test_looks_dead_rejects_error_and_block_pages():
    # Chrome net-error interstitial (dead proxy / DNS fail / timeout): must never score as success,
    # even when the expected text echoes in it (the TikTok @nba false-pass).
    err = ('<div id="main-frame-error" class="neterror"><div class="error-code">'
           'ERR_CONNECTION_TIMED_OUT</div>www.tiktok.com/@nba can\'t be reached</div>')
    assert Engine._looks_dead(err) is True
    # Served-200 bot wall with tiny visible text.
    assert Engine._looks_dead('<body>' + 'x' * 400 + '<div class="px-captcha">Access Denied</div></body>') is True
    # Real content with plenty of visible text is alive even if it mentions a marker word.
    assert Engine._looks_dead('<body>' + '<p>Normal article paragraph. </p>' * 300 + '</body>') is False
    assert Engine._looks_dead("") is True


def test_overturn_guard_rejects_redirect_to_wall():
    # A 403 later "overturned" by a 2xx is only genuine if we stayed on the requested page. A redirect
    # to a sign-in / region wall must NOT read as success. (Engine._redirected_to_wall is the pure core.)
    E = Engine
    url = "https://site.com/product/123"
    real = "<html><body>" + "Real product details here. " * 50 + "</body></html>"
    assert E._redirected_to_wall(url, "https://site.com/product/123?utm=x", real) is False  # same page -> genuine
    assert E._redirected_to_wall(url, "https://www.site.com/product/123", real) is False     # www-only differ -> same
    assert E._redirected_to_wall(url, "https://site.com/account/login", real) is True        # off-path -> wall
    assert E._redirected_to_wall(url, "https://login.other.com/product/123", real) is True   # host change -> wall
    pw = "<html><body><form><input type='password' name='pw'></form>" + "hi " * 80 + "</body></html>"
    assert E._redirected_to_wall(url, "https://site.com/product/123", pw) is True            # password -> login wall
    assert E._redirected_to_wall(url, "https://site.com/product/123", "<html>" + "<div></div>" * 40 + "</html>") is True  # empty shell
    assert E._redirected_to_wall(url, "", real) is False                                     # unreadable url -> doubt
    # fixed false positives
    assert not E._has_password("<style>input[type=password]{color:red}</style><p>hi</p>")    # CSS, not a field
    assert not E._has_password("<script>el.type='password'</script><p>hi</p>")               # JS, not a field
    assert E._has_password('<input TYPE = "PASSWORD">') and not E._has_password("<input type=text>")
    assert E._same_path("https://a.com/wiki/Caf%C3%A9", "https://a.com/wiki/Café")            # encoding-insensitive
    assert E._same_path("https://a.com/p/", "https://a.com/p") and not E._same_path("https://a.com/p", "https://a.com/q")


def test_overturn_gate_predicate():
    E = Engine
    url = "https://s.com/p"
    real = "<html><body>" + "content " * 60 + "</body></html>"
    login = "<html><body><input type=password></body></html>"
    assert E._overturn_blocks(403, 200, False, url, "https://s.com/account", real) is True   # off-path wall
    assert E._overturn_blocks(403, 200, False, url, "https://s.com/p", login) is True        # login wall
    assert E._overturn_blocks(403, 200, False, url, "https://s.com/p", real) is False        # genuine clear
    assert E._overturn_blocks(None, 200, False, url, "https://s.com/x", real) is False       # no refusal seen
    assert E._overturn_blocks(403, 403, False, url, "https://s.com/x", real) is False        # eff not 2xx
    assert E._overturn_blocks(403, 200, True, url, "https://s.com/x", real) is False         # already dead


def test_request_reason_scheme_and_fail_closed():
    e = Engine.__new__(Engine)   # no launch; exercise the pure guard logic only
    assert Engine._scheme_ok("https://a.com") and not Engine._scheme_ok("file:///etc/passwd")
    e.guard = None
    assert _run(e._request_reason("ftp://a.com")) == "Blocked non-http(s) URL"
    assert _run(e._request_reason("https://a.com")) is None          # no guard -> allow

    async def ok(u): return None
    async def no(u): return "nope: " + u
    async def boom(u): raise RuntimeError("dns down")
    e.guard = ok;   assert _run(e._request_reason("https://a.com")) is None
    e.guard = no;   assert _run(e._request_reason("https://a.com")).startswith("nope")
    e.guard = boom; assert "refused" in _run(e._request_reason("https://a.com"))   # fail closed


def test_guard_request_blocks_main_doc_only():
    e = Engine.__new__(Engine)
    e._main_frame_id = "MAIN"
    e._guard_block_reason = None
    sent = []

    async def fake_raw(method, params, sid=None): sent.append((method, params, sid))
    e._raw_send = fake_raw

    async def deny_private(u): return "Blocked private/local address" if "10.0.0.1" in u else None
    e.guard = deny_private

    _run(e._guard_request({"requestId": "1", "request": {"url": "http://10.0.0.1/"},
                           "resourceType": "Document", "frameId": "MAIN"}))
    assert sent[-1][0] == "Fetch.failRequest" and e._guard_block_reason          # main doc refused

    e._guard_block_reason = None
    _run(e._guard_request({"requestId": "2", "request": {"url": "http://10.0.0.1/ad"},
                           "resourceType": "Document", "frameId": "IFRAME"}))
    assert sent[-1][0] == "Fetch.failRequest" and e._guard_block_reason is None   # subframe: not main

    _run(e._guard_request({"requestId": "3", "request": {"url": "https://public.com/x"},
                           "resourceType": "XHR", "frameId": "MAIN"}, sid="CHILD"))
    assert sent[-1][0] == "Fetch.continueRequest" and sent[-1][2] == "CHILD"        # allowed, child session


def test_net_guarded_redirect_blocks_private_hop():
    seen = []

    class FakeResp:
        def __init__(self, status, location=None):
            self.status_code, self.text = status, "ok"
            self.headers = {"location": location} if location else {}

    class FakeSession:
        def __init__(self, script): self.script, self.i = script, 0
        async def get(self, url, **kw):
            assert kw.get("allow_redirects") is False   # must follow manually, not let curl auto-follow
            seen.append(url)
            r = self.script[self.i]; self.i += 1; return r

    async def guard(u):
        from urllib.parse import urlparse
        return "Blocked private/local address" if urlparse(u).hostname == "169.254.169.254" else None

    # public -> 302 -> metadata IP: the private hop is refused BEFORE its GET
    s = FakeSession([FakeResp(302, "http://169.254.169.254/latest/")])
    try:
        _run(net._guarded_get(s, "https://public.com/", guard, "chrome", 10, None, None))
        assert False, "redirect to a private host must be refused"
    except PermissionError as ex:
        assert "private" in str(ex).lower()
    assert seen == ["https://public.com/"]               # never fetched the private hop

    # a relative Location is resolved against the current url, then allowed through
    seen.clear()
    s2 = FakeSession([FakeResp(302, "/page2"), FakeResp(200)])
    r = _run(net._guarded_get(s2, "https://public.com/a", guard, "chrome", 10, None, None))
    assert r.status_code == 200 and seen == ["https://public.com/a", "https://public.com/page2"]


def test_net_guarded_blocks_file_scheme_and_hoplimit_escalates():
    class FakeResp:
        def __init__(self, status, location=None):
            self.status_code, self.text = status, "x"
            self.headers = {"location": location} if location else {}

    class FakeSession:
        def __init__(self, resp): self.resp = resp
        async def get(self, url, **kw): return self.resp

    async def allow(u): return None   # host guard allows all; the scheme check is independent of it

    # 302 -> file:// must be refused as a BLOCK (PermissionError), not followed to read a local file
    s = FakeSession(FakeResp(302, "file:///etc/secret"))
    try:
        _run(net._guarded_get(s, "https://pub.com/", allow, "chrome", 20, None, None))
        assert False, "file:// hop must be refused"
    except PermissionError:
        pass

    # an endless redirect loop -> RuntimeError (NOT PermissionError), so net leaves blocked=False -> escalate
    s2 = FakeSession(FakeResp(302, "https://pub.com/loop"))
    try:
        _run(net._guarded_get(s2, "https://pub.com/", allow, "chrome", 20, None, None, max_hops=3))
        assert False, "hop limit must raise"
    except PermissionError:
        assert False, "hop limit must not read as a guard block"
    except RuntimeError:
        pass


def test_crawl_does_not_escalate_on_guard_block(monkeypatch):
    from own_stack import engine as _eng, net as _net
    calls = {"engine": 0}

    async def fake_net(url, **kw):
        return _net.NetResult(url=url, status=None, html="", ok=False, blocked=True,
                              error="Blocked private/local address")

    async def fake_engine(url, **kw):
        calls["engine"] += 1
        return _eng.Result(url=url, final_url=url, status=None, html="", ok=False, blocked=True)

    monkeypatch.setattr(_net, "fetch", fake_net)
    monkeypatch.setattr(_eng, "fetch", fake_engine)
    f = _run(crawl.fetch("https://pub.com/"))                    # net returns blocked...
    assert f.layer == "guard" and not f.ok and calls["engine"] == 0   # ...so the engine is never launched


def test_aexit_propagates_cancellation_but_still_cleans(tmp_path):
    e = Engine.__new__(Engine)
    prof = tmp_path / "p"; prof.mkdir()
    e.profile_dir, e._reader_task, e.ws, e.target_id = str(prof), None, None, "T"

    async def boom_send(*a, **k): raise asyncio.CancelledError()
    e._send = boom_send   # the graceful closeTarget await is cancelled by an outer timeout

    class FakeProc:
        def __init__(self): self.terminated = False
        def terminate(self): self.terminated = True
        def wait(self, timeout=None): return 0
        def kill(self): pass
    e.proc = FakeProc()

    try:
        _run(e.__aexit__(None, None, None))
        assert False, "CancelledError must propagate, not be swallowed"
    except asyncio.CancelledError:
        pass
    assert e.proc.terminated and not os.path.exists(str(prof))   # ...yet still cleaned up


def test_crawl_guard_refuses_entry_without_launching():
    async def deny(u): return "Blocked private/local address"
    f = _run(crawl.fetch("http://10.0.0.1/", guard=deny))   # returns before net/engine -> no network
    assert not f.ok and f.layer == "guard" and "private" in (f.error or "").lower()


def test_aexit_hard_cleanup_runs_even_on_error(tmp_path):
    e = Engine.__new__(Engine)
    prof = tmp_path / "prof"; prof.mkdir(); (prof / "f").write_text("x")
    e.profile_dir, e.target_id, e._reader_task = str(prof), None, None

    class FakeWS:
        async def close(self): raise RuntimeError("ws broke")   # graceful close fails...

    class FakeProc:
        def __init__(self): self.terminated = False
        def terminate(self): self.terminated = True
        def wait(self, timeout=None): return 0
        def kill(self): pass

    e.ws, e.proc = FakeWS(), FakeProc()
    _run(e.__aexit__(None, None, None))
    assert e.proc.terminated and not os.path.exists(str(prof))   # ...yet proc killed + profile removed


def test_sweep_profiles_age_gated(tmp_path):
    from own_stack import sweep
    old = tmp_path / "own_stack_111_22"; old.mkdir(); (old / "f").write_text("x")
    fresh = tmp_path / "own_stack_333_44"; fresh.mkdir()
    other = tmp_path / "chrome_cache"; other.mkdir()               # not ours
    old_mtime = time.time() - 3600
    os.utime(old, (old_mtime, old_mtime))                          # make `old` an hour old

    # lists only the old own_stack_ dir
    assert sweep.stale_profiles(min_age_s=600, temp=str(tmp_path)) == [str(old)]
    removed = sweep.sweep_profiles(min_age_s=600, temp=str(tmp_path))
    assert removed == 1
    assert not old.exists()                                        # old own_stack_ gone
    assert fresh.exists() and other.exists()                       # a live-age profile and non-ours kept


def test_extract_layer():
    from own_stack.extract import extract, demo
    demo()                                              # module self-check (asserts inside)
    page = ("<html><body><article><p>" + "Real body words here. " * 20 + "</p></article>"
            "<nav>Home About Contact</nav><footer>Follow us on Twitter. Subscribe now.</footer>"
            "</body></html>")
    txt = extract(page, "https://e.com/p", fmt="text")
    assert "Real body words" in txt
    assert "Follow us on Twitter" not in txt            # social boilerplate line dropped
    assert extract(b"<html><article><p>raw bytes accepted here ok</p></article></html>", fmt="text")
    assert extract("", fmt="text") == ""                # empty -> empty, no crash
    assert extract("no tags here", fmt="text") == "no tags here"   # plain text passes through


def test_cookie_jar_roundtrip_expiry_and_safety(tmp_path, monkeypatch):
    import os
    monkeypatch.setenv("OWN_STACK_COOKIE_DIR", str(tmp_path))
    now = time.time()
    jar = [
        {"name": "cf_clearance", "value": "abc", "domain": ".x.com",
         "expires": now + 600, "secure": True, "junk": "not a setCookies field"},
        {"name": "sess", "value": "1", "domain": "x.com", "expires": -1},    # session cookie: kept
        {"name": "old", "value": "2", "domain": "x.com", "expires": now - 10},  # expired: dropped
        {"value": "noname"},                                                 # no name: dropped
    ]
    cookies.save("x.com", jar, "ctxA")
    got = cookies.load("x.com", "ctxA")
    assert {c["name"] for c in got} == {"cf_clearance", "sess"}              # expired + nameless gone
    assert all("junk" not in c for c in got)                                 # only setCookies fields kept
    assert cookies.load("x.com", "ctxB") == []                              # different identity -> own jar
    assert cookies.load("never-seen.com", "ctxA") == []                     # missing host -> []
    cookies.clear("x.com", "ctxA")
    assert cookies.load("x.com", "ctxA") == []                              # clear() drops the jar
    # a hostile host string stays inside the jar dir (never escapes via ../)
    p = os.path.abspath(cookies._path("../../etc/passwd", "ctxA"))
    assert os.path.dirname(p) == os.path.abspath(str(tmp_path))


def test_net_impersonate_prefers_windows_preset():
    from own_stack.net import _pick, _impersonate, _supported_chrome, _WINDOWS_PRESET_MAJORS
    # curl_cffi 0.17: majors 151/152 are Windows; the rest (<=150) are macOS.
    sup = [(152, "chrome152"), (151, "chrome151"), (150, "chrome150"),
           (142, "chrome142"), (131, "chrome131")]   # newest first
    assert _pick(159, sup) == "chrome152"   # newest Windows preset, closest to installed 159
    assert _pick(151, sup) == "chrome151"   # exact Windows match
    assert _pick(145, sup) == "chrome151"   # nearest WINDOWS preset to 145 (not the closer mac 142/150)
    # no Windows preset available -> last-resort closest overall (documented OS-mismatch fallback)
    assert _pick(159, [(142, "chrome142"), (131, "chrome131")]) == "chrome142"
    assert _pick(159, []) == "chrome"
    # live: curl_cffi 0.17 is installed here, so discovery is non-empty and the choice is a Windows preset
    sup_live = _supported_chrome()
    assert sup_live and all(not t.endswith(("_android", "_macos")) for _, t in sup_live)
    assert int(_impersonate().replace("chrome", "").rstrip("a")) in _WINDOWS_PRESET_MAJORS


def test_parse_proxy_socks5h_translates_for_chrome():
    # Chrome's --proxy-server has no socks5h; it must become socks5 (which still resolves at the proxy).
    server, user, pwd = _parse_proxy("socks5h://127.0.0.1:9050")
    assert server == "socks5://127.0.0.1:9050" and user is None
    # Credentials are split off (last '@'), not fed to --proxy-server.
    server, user, pwd = _parse_proxy("http://u:p@host:8080")
    assert server == "http://host:8080" and user == "u" and pwd == "p"


def test_humanize_selfcheck():
    # Runs humanize's own asserted self-check (velocity profile, curvature, oracle) under pytest,
    # so a motion regression fails CI, not just `python -m own_stack.humanize`.
    from own_stack import humanize
    humanize._demo()
