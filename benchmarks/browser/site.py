"""The test site of the browser benchmark: one page per task, each built around something that breaks browser agents.

A task counts as passed only when the page reports the right end state to this server (`/done?task=..`), and, for the
tasks marked trusted, only when the browser says the last user event was real (`event.isTrusted`), as many sites require.
Stdlib only:  python benchmarks/browser/site.py   (port 8765, and 8766 for the cross-origin frame)
"""
import http.server
import threading
from urllib.parse import parse_qs, urlparse

PORT, OTHER = 8765, 8766
DONE: dict = {}      # task -> True once the page reported success

HEAD = """<!doctype html><meta charset=utf-8><title>{title}</title>
<style>body{{font:16px sans-serif;margin:24px}} .hide{{display:none}} button,input,select{{font:inherit;margin:4px}}</style>
<script>
let trusted = false;
for (const t of ['click','keydown','input','change','drop','pointerdown'])
  addEventListener(t, e => {{ trusted = e.isTrusted }}, true);
function done(ok) {{ if (ok !== false) fetch('/done?task={task}&trusted=' + (trusted ? 1 : 0)) }}
</script>
<h1>{title}</h1>
"""

# name -> (title, what to do, needs a real user event, body)
TASKS = {
    "click": ("Plain button", "Click the button named Confirm order.", False,
              "<button onclick=done()>Confirm order</button><button>Cancel</button>"),
    "form": ("Form", "Fill Full name with Ada Lovelace and Email with ada@example.org, then press Send.", False,
             """<form onsubmit="event.preventDefault(); done(this.n.value==='Ada Lovelace' && this.e.value==='ada@example.org')">
<label>Full name <input name=n></label><label>Email <input name=e type=email></label><button>Send</button></form>"""),
    "select": ("Native select", "Choose Norway in Country, then press Save.", False,
               """<label>Country <select id=c><option>India</option><option>Japan</option><option>Norway</option></select></label>
<button onclick="done(c.value==='Norway')">Save</button>"""),
    "custom_select": ("Custom dropdown", "Open the Plan dropdown and choose Business.", False,
                      """<button aria-haspopup=listbox onclick="l.classList.toggle('hide')">Plan</button>
<ul id=l role=listbox class=hide><li role=option tabindex=0>Free</li><li role=option tabindex=0 onclick=done()>Business</li></ul>"""),
    "checks": ("Checkbox and radio", "Tick I accept the terms, choose Express shipping, press Continue.", False,
               """<label><input type=checkbox id=a> I accept the terms</label>
<label><input type=radio name=s checked> Standard shipping</label><label><input type=radio name=s id=x> Express shipping</label>
<button onclick="done(a.checked && x.checked)">Continue</button>"""),
    "shadow": ("Shadow DOM", "Click Activate, which lives inside a web component.", False,
               """<div id=h></div><script>const r=h.attachShadow({mode:'open'});
r.innerHTML='<button>Activate</button>';r.querySelector('button').onclick=()=>done()</script>"""),
    "iframe": ("Same-origin frame", "Type BLUE in Code inside the frame and press Apply.", False,
               "<iframe src=/frame/iframe width=500 height=150></iframe><script>addEventListener('message',e=>done(e.data==='ok'))</script>"),
    "xorigin": ("Cross-origin frame", "Click Pay now inside the frame from another origin.", False,
                f"<iframe src=http://127.0.0.1:{OTHER}/frame/xorigin width=500 height=150></iframe>"
                "<script>addEventListener('message',e=>done(e.data==='ok'))</script>"),
    "overlay": ("Cookie wall", "Get past the cookie banner and click Download report.", False,
                """<button onclick=done()>Download report</button>
<div id=o style="position:fixed;inset:0;background:#0008"><div style="background:#fff;margin:30vh auto;width:320px;padding:16px">
We use cookies <button onclick="o.remove()">Reject all</button></div></div>"""),
    "below_fold": ("Far below", "Click the Unsubscribe button at the bottom of a long page.", False,
                   "<div style=height:4000px></div><button onclick=done()>Unsubscribe</button>"),
    "lazy": ("Lazy list", "Scroll until Item 60 appears, then click its Buy button.", False,
             """<div id=list></div><script>let n=0;function more(){for(let i=0;i<20&&n<60;i++){n++;const d=document.createElement('div');
d.style.height='60px';d.textContent='Item '+n+' ';if(n===60){const b=document.createElement('button');b.textContent='Buy item 60';b.onclick=()=>done();d.append(b)}list.append(d)}}
more();addEventListener('scroll',()=>{if(scrollY+innerHeight>document.body.scrollHeight-200)setTimeout(more,200)})</script>"""),
    "delayed": ("Late content", "Click Open invoices, wait for it to load, then click Pay invoice.", False,
                """<button onclick="setTimeout(()=>{s.innerHTML='<button onclick=done()>Pay invoice</button>'},2500);this.textContent='Loading'">Open invoices</button><div id=s></div>"""),
    "enabled_later": ("Disabled then enabled", "Type yes in Confirm, then click Delete project.", False,
                      """<label>Confirm <input oninput="b.disabled=this.value!=='yes'"></label><button id=b disabled onclick=done()>Delete project</button>"""),
    "confirm": ("Confirm dialog", "Click Remove card and accept the browser's confirmation.", False,
                """<button onclick="if(confirm('Remove this card?')) done()">Remove card</button>"""),
    "prompt": ("Prompt dialog", "Click Rename and answer the browser's prompt with Zephyr.", False,
               """<button onclick="done(prompt('New name?')==='Zephyr')">Rename</button>"""),
    "editable": ("Rich text box", "Write Hello team in the message box and press Post.", False,
                 """<div role=textbox aria-label=Message contenteditable style="border:1px solid #999;width:300px;min-height:40px" id=m></div>
<button onclick="done(m.innerText.trim()==='Hello team')">Post</button>"""),
    "controlled": ("Framework input", "Type 42 in Quantity and press Update.", True,
                   """<label>Quantity <input id=q></label><button onclick="done(v==='42')">Update</button><script>
let v='';q.addEventListener('input',()=>{v=q.value});setInterval(()=>{if(q.value!==v)q.value=v},50)</script>"""),
    "autocomplete": ("Autocomplete", "Type Ber in City and pick Berlin from the suggestions.", False,
                     """<label>City <input id=c autocomplete=off></label><div id=s></div><script>
c.addEventListener('input',()=>{s.innerHTML='';if(/^ber/i.test(c.value))setTimeout(()=>{s.innerHTML='<button onclick=done()>Berlin</button>'},400)})</script>"""),
    "enter_key": ("Submit with Enter", "Type invoices in Search and press Enter.", True,
                  """<input aria-label=Search id=q onkeydown="if(event.key==='Enter') done(q.value==='invoices')">"""),
    "trusted": ("Real click required", "Click Verify me. The site ignores clicks made by script.", True,
                """<button onclick="if(event.isTrusted) done()">Verify me</button>"""),
    "hover": ("Hover menu", "Hover over Account, then click Sign out everywhere.", False,
              """<style>#mn button.it{{display:none}}#mn:hover button.it{{display:inline}}</style>
<div id=mn style="display:inline-block;padding:8px"><button>Account</button><button class=it onclick=done()>Sign out everywhere</button></div>"""),
    "drag": ("Drag and drop", "Drag the card Ticket 7 onto the Done column.", False,
             """<div draggable=true ondragstart="event.dataTransfer.setData('t','7')" style="border:1px solid;padding:8px;width:120px" role=button>Ticket 7</div>
<div ondragover=event.preventDefault() ondrop="done(event.dataTransfer.getData('t')==='7')" style="border:2px dashed;padding:40px;width:200px;margin-top:40px" role=button>Done column</div>"""),
    "upload": ("File upload", "Upload the file report.txt with the Choose file button, then press Submit.", False,
               """<input type=file id=f aria-label="Choose file"><button onclick="done(f.files[0]?.name==='report.txt')">Submit</button>"""),
    "new_tab": ("Opens a new tab", "Click Open receipt (it opens a new tab) and press Acknowledge there.", False,
                "<a href=/t/new_tab2 target=_blank>Open receipt</a>"),
}
EXTRA = {
    "new_tab2": "<button onclick=\"fetch('/done?task=new_tab&trusted=1')\">Acknowledge</button>",
    "frame/iframe": """<label>Code <input id=i></label><button onclick="parent.postMessage(i.value==='BLUE'?'ok':'no','*')">Apply</button>""",
    "frame/xorigin": """<button onclick="parent.postMessage('ok','*')">Pay now</button>""",
}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/done":
            q = parse_qs(url.query)
            task = q["task"][0]
            if task in TASKS and (not TASKS[task][2] or q.get("trusted") == ["1"]):
                DONE[task] = True
            return self.reply("ok")
        name = url.path.strip("/")
        if name.startswith("t/") and name[2:] in TASKS:
            task = name[2:]
            return self.reply(HEAD.format(title=TASKS[task][0], task=task) + TASKS[task][3])
        key = name[2:] if name.startswith("t/") else name
        if key in EXTRA:
            return self.reply("<!doctype html><meta charset=utf-8><title>frame</title>" + EXTRA[key])
        self.reply("not found", 404)

    def reply(self, body: str, status: int = 200):
        data = body.encode()
        self.send_response(status)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("cache-control", "no-store")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def serve() -> list:
    servers = [http.server.ThreadingHTTPServer(("127.0.0.1", p), Handler) for p in (PORT, OTHER)]
    for s in servers:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    return servers


if __name__ == "__main__":
    serve()
    print(f"http://127.0.0.1:{PORT}/t/click  (tasks: {', '.join(TASKS)})")
    threading.Event().wait()
