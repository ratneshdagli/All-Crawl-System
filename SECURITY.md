# Security

ACS fetches pages an agent chooses and can drive your own browser. Treat it like any tool that acts as you.

## Report a problem

Use GitHub's private reporting: **Security → Report a vulnerability** on the repository. Please do not open a public issue
for something exploitable.

## What is defended, and how

| Threat | Defence |
|---|---|
| A page or agent makes ACS read your router, local services or cloud metadata | Every URL and redirect hop is checked against private and local addresses (`acs/utils/netguard.py`) |
| DNS rebinding of a fetched site (public address when checked, private when used) | A loopback forward proxy resolves once, checks, and connects to that address (`acs/utils/egress.py`) |
| DNS rebinding or cross-site requests against ACS itself | Only known `Host` names are answered (`ACS_ALLOWED_HOSTS`), and CORS is limited to localhost |
| An internet caller acting as you | The public endpoint (`acs.mcp_http`) uses a secret path, refuses the browser tools, logins, saved files and private addresses |
| An agent doing damage in your Chrome | Guards in `acs/browser.py`: private addresses, password and card fields, upload folders, `eval` off by default |
| Other devices using the second-machine worker | A shared token (`ACS_WORKER_TOKEN`) |

## What is **not** covered

- **The REST API and `/mcp` have no login.** Any program running as you can call them. They bind to `127.0.0.1`; do not
  publish port 8900.
- The DNS-pinning proxy does not carry traffic from **your Chrome, Camoufox, Firecrawl, Jina Reader or yt-dlp**, and it
  is skipped when you set `HTTP(S)_PROXY` or a per-request proxy. Those paths rely on the address check alone.
- `webhook_url` (local REST API only) is posted to as given, including local addresses.
- Page content is untrusted. ACS returns it to your agent as text; it cannot stop a model from obeying instructions
  written inside a page. Keep approval on for actions that matter.
