"""The disguise JS, injected via CDP Page.addScriptToEvaluateOnNewDocument BEFORE any page script.

Two modes:
  - Default (noise=False): inject NOTHING. This is the important finding. Real Chrome
    `--headless=new` (v159 here) + the `--disable-blink-features=AutomationControlled` launch flag +
    CDP Emulation (UA / platform / client-hints / timezone / locale / screen, which reach Web
    Workers too) ALREADY pass the detectors cleanly, verified live:
        sannysoft 23/0 · rebrowser 16/16 applicable (runtimeEnableLeak + workerConsistency green) ·
        deviceandbrowserinfo -> human.
    Any navigator/chrome/plugins/permissions override here is redundant with what the modern browser
    now does, AND the `Function.toString` Proxy needed to hide such overrides is itself the tell:
    rebrowser's `nativeTampering` test catches "native functions wrapped in a Proxy". So the cleanest,
    least-detectable disguise is to add nothing and let the real browser be real.
  - noise=True (opt-in): add seeded canvas/WebGL/audio spoofing for anti-linking across sessions.
    This DOES tamper (toString Proxy + getParameter wrap) and DOES break worker-consistency
    (main-world spoof does not reach a Web Worker), so it trips rebrowser nativeTampering /
    deviceandbrowserinfo `hasInconsistentWorkerValues`. Use only when cross-session unlinkability
    matters more than passing a consistency check (e.g. a box whose real GPU is SwiftShader).
"""
from __future__ import annotations

import json

from .fingerprint import Fingerprint


def build(fp: Fingerprint, noise: bool = False) -> str:
    # Default: the real browser + launch flags + CDP Emulation IS the disguise. Injecting JS only
    # adds a tamper signature. See module docstring for the live detector scores that prove this.
    if not noise:
        return ""
    cfg = {"screen": {"w": fp.screen_w, "h": fp.screen_h, "aw": fp.avail_w, "ah": fp.avail_h,
                      "dpr": fp.dpr},
           "vendor": fp.webgl_vendor, "renderer": fp.webgl_renderer,
           "canvasSeed": fp.canvas_seed, "audioSeed": fp.audio_seed}
    return _TEMPLATE.replace("__CFG__", json.dumps(cfg)).replace("__NOISE__", _NOISE)


# One IIFE. Guarded so re-injection into a child frame does not throw.
_TEMPLATE = r"""
(() => {
  const CFG = __CFG__;
  if (window.__own_stack__) return;
  Object.defineProperty(window, '__own_stack__', {value: true, enumerable: false});

  // --- native-code masking: an overridden fn must still toString() as native --------------------
  const nativeToString = Function.prototype.toString;
  const faked = new WeakMap();
  const mask = (fn, name) => {
    faked.set(fn, `function ${name || fn.name || ''}() { [native code] }`);
    return fn;
  };
  const tsProxy = new Proxy(nativeToString, {
    apply(target, thisArg, args) {
      if (faked.has(thisArg)) return faked.get(thisArg);
      return Reflect.apply(target, thisArg, args);
    }
  });
  mask(tsProxy, 'toString');
  Function.prototype.toString = tsProxy;

  const define = (obj, prop, getter) => {
    try {
      Object.defineProperty(obj, prop, {get: mask(getter, 'get ' + prop), configurable: true, enumerable: true});
    } catch (e) {}
  };

  // --- navigator.webdriver ----------------------------------------------------------------------
  define(Navigator.prototype, 'webdriver', () => false);

  // --- core navigator values --------------------------------------------------------------------
  // platform/language/languages/userAgent are set via CDP Emulation (engine.py), which applies to
  // workers too, so main thread and workers agree. hardwareConcurrency and deviceMemory are left at
  // the real, plausible machine values ON PURPOSE: a JS override here would NOT reach a Web Worker,
  // and the mismatch (main spoofed vs worker real) is the `hasInconsistentWorkerValues` bot tell.
  // vendor is Navigator-only (not on WorkerNavigator), so overriding it creates no inconsistency.
  define(Navigator.prototype, 'vendor', () => 'Google Inc.');

  // --- window.chrome (headless omits most of it) ------------------------------------------------
  if (!window.chrome) { window.chrome = {}; }
  const chrome = window.chrome;
  if (!chrome.runtime) chrome.runtime = {};
  chrome.app = chrome.app || {isInstalled: false,
    InstallState: {DISABLED: 'disabled', INSTALLED: 'installed', NOT_INSTALLED: 'not_installed'},
    RunningState: {CANNOT_RUN: 'cannot_run', READY_TO_RUN: 'ready_to_run', RUNNING: 'running'}};
  chrome.csi = chrome.csi || function () {
    return {onloadT: Date.now(), startE: Date.now(), pageT: performance.now(), tran: 15}; };
  chrome.loadTimes = chrome.loadTimes || function () {
    return {requestTime: performance.timing.navigationStart / 1000,
      startLoadTime: performance.timing.navigationStart / 1000,
      commitLoadTime: performance.timing.responseStart / 1000,
      finishDocumentLoadTime: performance.timing.domContentLoadedEventEnd / 1000,
      finishLoadTime: performance.timing.loadEventEnd / 1000,
      firstPaintTime: performance.now() / 1000, firstPaintAfterLoadTime: 0,
      navigationType: 'Other', wasFetchedViaSpdy: true, wasNpnNegotiated: true,
      npnNegotiatedProtocol: 'h2', wasAlternateProtocolAvailable: false,
      connectionInfo: 'h2'}; };
  mask(chrome.csi, 'csi'); mask(chrome.loadTimes, 'loadTimes');

  // --- permissions: Notification state must agree with Notification.permission -------------------
  try {
    const q = Permissions.prototype.query;
    const wrapped = function query(p) {
      if (p && p.name === 'notifications') {
        return Promise.resolve({state: Notification.permission === 'denied' ? 'denied' : 'prompt',
          onchange: null});
      }
      return Reflect.apply(q, this, arguments);
    };
    Permissions.prototype.query = mask(wrapped, 'query');
  } catch (e) {}

  // --- plugins / mimeTypes: Chrome's default PDF set (empty in old headless) ---------------------
  try {
    const plug = (name, fn, desc) => ({name, filename: fn, description: desc, length: 1});
    const data = [
      plug('PDF Viewer', 'internal-pdf-viewer', 'Portable Document Format'),
      plug('Chrome PDF Viewer', 'internal-pdf-viewer', 'Portable Document Format'),
      plug('Chromium PDF Viewer', 'internal-pdf-viewer', 'Portable Document Format'),
      plug('Microsoft Edge PDF Viewer', 'internal-pdf-viewer', 'Portable Document Format'),
      plug('WebKit built-in PDF', 'internal-pdf-viewer', 'Portable Document Format'),
    ];
    const arr = Object.create(PluginArray.prototype);
    data.forEach((p, i) => { arr[i] = p; });
    Object.defineProperty(arr, 'length', {value: data.length});
    define(Navigator.prototype, 'plugins', () => arr);
  } catch (e) {}

  // --- screen -----------------------------------------------------------------------------------
  define(Screen.prototype, 'width', () => CFG.screen.w);
  define(Screen.prototype, 'height', () => CFG.screen.h);
  define(Screen.prototype, 'availWidth', () => CFG.screen.aw);
  define(Screen.prototype, 'availHeight', () => CFG.screen.ah);
  define(Screen.prototype, 'colorDepth', () => 24);
  define(Screen.prototype, 'pixelDepth', () => 24);
  try { define(window, 'devicePixelRatio', () => CFG.screen.dpr); } catch (e) {}

__NOISE__
  // WebRTC real-IP leak is handled at launch (--webrtc-ip-handling-policy / --force-...) in engine.py;
  // a JS override of RTCPeerConnection is itself a tell, so we do not add one here.
})();
"""


# Opt-in only (noise=True). Spoofs canvas/WebGL/audio. NOTE: these DO NOT reach a Web Worker /
# OffscreenCanvas, so with noise on, a worker-vs-main comparison can flag inconsistency. Use only
# when anti-linking matters more than passing a worker-consistency check (or on a box whose real
# renderer is SwiftShader).
_NOISE = r"""
  // --- WebGL vendor / renderer (UNMASKED_* params) ----------------------------------------------
  const patchGL = (proto) => {
    if (!proto) return;
    const gp = proto.getParameter;
    proto.getParameter = mask(function getParameter(p) {
      if (p === 37445) return CFG.vendor;    // UNMASKED_VENDOR_WEBGL
      if (p === 37446) return CFG.renderer;  // UNMASKED_RENDERER_WEBGL
      return Reflect.apply(gp, this, arguments);
    }, 'getParameter');
  };
  patchGL(window.WebGLRenderingContext && WebGLRenderingContext.prototype);
  patchGL(window.WebGL2RenderingContext && WebGL2RenderingContext.prototype);

  // --- canvas noise (seeded, stable within session) ---------------------------------------------
  let s = CFG.canvasSeed >>> 0;
  const rnd = () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
  const jitter = (data) => {
    for (let i = 0; i < data.length; i += 4) {
      if (rnd() < 0.02) {               // perturb ~2% of pixels by +-1
        data[i]   = Math.max(0, Math.min(255, data[i]   + (rnd() < .5 ? -1 : 1)));
        data[i+1] = Math.max(0, Math.min(255, data[i+1] + (rnd() < .5 ? -1 : 1)));
        data[i+2] = Math.max(0, Math.min(255, data[i+2] + (rnd() < .5 ? -1 : 1)));
      }
    }
  };
  try {
    const gid = CanvasRenderingContext2D.prototype.getImageData;
    CanvasRenderingContext2D.prototype.getImageData = mask(function getImageData() {
      const img = Reflect.apply(gid, this, arguments);
      const saved = s; jitter(img.data); s = saved; return img;
    }, 'getImageData');
    const toURL = HTMLCanvasElement.prototype.toDataURL;
    HTMLCanvasElement.prototype.toDataURL = mask(function toDataURL() {
      try { const ctx = this.getContext('2d');
        if (ctx) { const d = ctx.getImageData(0, 0, this.width, this.height);
          const saved = s; jitter(d.data); s = saved; ctx.putImageData(d, 0, 0); } } catch (e) {}
      return Reflect.apply(toURL, this, arguments);
    }, 'toDataURL');
  } catch (e) {}

  // --- audio noise ------------------------------------------------------------------------------
  try {
    let a = CFG.audioSeed >>> 0;
    const arnd = () => { a = (a * 1103515245 + 12345) >>> 0; return a / 4294967296; };
    const gcd = AudioBuffer.prototype.getChannelData;
    AudioBuffer.prototype.getChannelData = mask(function getChannelData() {
      const buf = Reflect.apply(gcd, this, arguments);
      for (let i = 0; i < buf.length; i += 100) buf[i] += (arnd() - 0.5) * 1e-7;
      return buf;
    }, 'getChannelData');
  } catch (e) {}
"""
