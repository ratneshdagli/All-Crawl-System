# ACS browser tool: extension side

Server sends `{id, op: "browser", cmd, args}`; `background.js` hands it to `browserCmd()` in `browser.js`.
Every reply is `{ok, tab, url, title, dialog, ...}`, plus `dialogs_seen` when alerts were auto-accepted.
On `ok:false` the reply carries `error` in plain words, ending with what to do next.

## Files
- `browser.js`: state, debugger, per-tab queue, window handling, and the commands tabs, open, use, close, status,
  navigate, wait, snapshot, find, text, screenshot, eval, console, network, record, batch, dialog, resize.
- `browser_act.js`: the `act` kinds click, dblclick, rightclick, hover, submit, drag, scroll, scroll_to, type,
  fill, key, select, check, clear, focus, upload, dialog and resize. `dialog` and `resize` also work as top-level
  cmds, because `acs/browser.py` sends them that way.
- `browser_page.js`: the in-page agent. It is injected into each frame's isolated world together with
  `browser_helpers.js`, and keeps refs in `window.__acsRefs` (ref -> WeakRef). It never writes to the page DOM.
- `browser_helpers.js`: pure helpers (target and key parsing, snapshot diff, URL redaction, sensitive-field
  check, JPEG size). Tested by `test/browser_helpers.test.js`: run `node extension/test/browser_helpers.test.js`.

## Behaviour worth knowing
- **Tabs and window.** All tabs ACS opens live in one ACS window, shared with the fetch/ask_google code
  It holds a blank `about:blank#acs` tab so it is created once, not per job. That window is minimized as soon as it is created and is never restored (restoring it popped Chrome
  over the user's other apps); focus emulation keeps input and screenshots working there. Adopted tabs (`use`) are never moved, resized or focused, and `close` on
  them only detaches. There are at most 8 ACS tabs. Tabs stay open until they are closed (`close`, with `force` for any one tab by id). The debugger leaves tabs
  idle for 5 min.
- **Worker restarts.** The tab list, current tab, window id and window size are kept in `chrome.storage.session`,
  so a cold service worker still knows which tabs it owns. Console and network buffers, the last snapshot and
  recordings are memory-only and start empty again. A stale debugger session is detached and attached again
  automatically.
- **Serialized commands.** Commands are serialized per tab. Every CDP call has a timeout (4 s, 15 s for screenshot
  and eval, 10 s for setting upload files), every page script has a timeout (8 to 12 s), and each command has an
  overall cap (30 s, or `timeout` + 15 s for open/navigate/wait, `timeout` at most 120).
- **Real input.** Clicks, typing, keys, wheel and drag go through `Input.dispatch*` using the same curved mouse
  path as `realClick`, plus `typeText`, `rnd` and `nap` from background.js. `realClick` itself is not reused
  because it takes a top-frame CSS selector; this tool aims at coordinates, including elements inside iframes. When
  the debugger cannot attach, or an element's on-screen position is unknown, it falls back to in-page events and
  says `input:"synthetic"` with the reason. `fill`, `clear`, `focus`, `scroll_to`, `scroll to:top|bottom` and native
  `<select>` are in-page by design (a native select popup cannot be clicked) and also report `"synthetic"`.
- **Snapshot refs.** A snapshot renumbers refs from 1 in every frame. Sub-frame refs are `f<frameId>e<N>`, and
  sub-frame trees appear under a `frame fN "<url>"` header. `diff:true` compares lines with refs and indentation
  ignored, and returns the full tree when more than 60% changed. Hidden file inputs are listed and marked `hidden`.
- **Guards.**
  - `click`/`dblclick` refuse form-submit controls (including a span inside one, and a point target that lands on
    one).
  - `type`/`fill` refuse sensitive fields unless `allow_sensitive === true`.
  - Typed text is echoed only when the field is not sensitive and the text is 40 chars or fewer; otherwise only its
    length is shown.
  - Password values in snapshots show as `value=(hidden)`.
  - Network capture stores method, redacted URL, status, type, ms and size only, never headers, cookies or bodies.
    URL params whose names look secret (token, key, secret, auth, password, sig, session, code, jwt, credential) and
    user:pass in URLs are redacted.
- **Dialogs.** `alert` is accepted at once and listed in `dialogs_seen`. confirm, prompt and beforeunload wait for
  `dialog`, and are dismissed after 30 s. While a dialog is open, page commands refuse with a message saying to
  answer it first. An act whose click opened a dialog still returns success and mentions the dialog.
- **Upload.** The input is found by the target itself, its label, a file input inside it, the nearest one around
  it, or the first one on the page, and the result says which (`found_by`). The same node is then located in the
  main world by its child-index path through `Runtime.evaluate`, and `DOM.setFileInputFiles` is applied. File
  contents are never read.

## Deviations from the protocol, and why
- **Upload events.** Upload does not dispatch its own `input`/`change` events. Chrome's `DOM.setFileInputFiles`
  already fires both, and firing them again could make a page upload twice.
- **Cross-origin iframes.** These are reached with `Target.setAutoAttach {flatten: true}` child sessions (commands
  sent with `{tabId, sessionId}`, Chrome 125+), not `chrome.debugger.getTargets()`. Flat child sessions are the
  supported way to reach out-of-process iframes from `chrome.debugger`.
- **Iframe offsets.** These come from the page side, not from `DOM.getFrameOwner`: the child frame finds its index
  in `parent.frames` (allowed cross-origin), and the parent finds the `<iframe>` whose `contentWindow` is that frame
  (falling back to a `src` match). This avoids mapping extension frame ids to CDP frame ids. If the offset still
  cannot be found, the act falls back to in-page events and says so.
- **`wait` results.** `wait` returns `{met: true, waited_ms}` on success. On timeout it returns `ok:false` with an
  error, instead of `{ok:false}` inside a successful reply.
- **Permissions.** Added `webNavigation` (frame tree for iframe offsets and frame URLs) and `storage` (state that
  survives a worker restart). `debugger`, `tabs` and `scripting` were already there. `downloads` is not used.

## Known limits
- **Untested in a live browser.** None of this has run in Chrome yet. It was checked with `node --check`, the
  helper tests, and a load test of background.js against a fake `chrome` object (dispatch, queue, refusals,
  redaction, dialogs, batch, upload call sequence). Still to try in a real browser: snapshot and find on real
  pages, shadow DOM, iframe offsets (same-origin and cross-origin), real clicks, typing and keys, drag (including
  HTML5 drag-and-drop through `Input.setInterceptDrags`), upload into a cross-origin iframe, screenshots of a
  minimized window, dialogs, and recording.
- **Shadow DOM and some frames.** Closed shadow roots cannot be read. `about:blank`/`srcdoc` iframes are not
  injected (Chrome's `executeScript` does not reach them).
- **Coordinates.** CSS transforms or zoom on an iframe element make its computed offset wrong.
- **Popup windows.** A popup opened with `window.open(..., features)` gets its own normal window. Chrome decides
  that, and it may take focus.
- **Debugger infobar.** While attached, Chrome shows its "is debugging this browser" bar. Some anti-bot scripts can
  notice `Runtime.enable`, which the console capture needs.
- **Adopted background tabs.** Screenshots of a background tab the user owns may time out. ACS never brings the
  user's tab to the front.
