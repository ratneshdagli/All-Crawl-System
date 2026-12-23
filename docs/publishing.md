# Publishing ACS

These steps use your own accounts, so they are run by hand. Order matters: the MCP Registry checks that the PyPI
package exists and that its README carries the `mcp-name` line.

## Before the first release

- [ ] `python -m pytest -q tests` passes and the GitHub "tests" workflow is green.
- [ ] `version` in `pyproject.toml` and `server.json` match.
- [ ] `uv build` and look inside `dist/`: no `.env`, `.mcp_secret` or `extension/acs_token.js`.

## 1. PyPI

Create a PyPI account and an API token, then:

```powershell
uv build
```

```powershell
uv publish
```

`uv publish` asks for the token. A published version can never be replaced, only followed by a new one.
Afterwards, change the README's install commands to `pip install all-crawl-system`.

## 2. MCP Registry

Install `mcp-publisher` from <https://github.com/modelcontextprotocol/registry/releases>, then from the repository root:

```powershell
mcp-publisher login github
```

```powershell
mcp-publisher publish
```

## 3. Container image (GitHub Container Registry or Docker Hub)

```powershell
docker build --target lite -t ghcr.io/ratneshdagli/all-crawl-system:lite .
```

```powershell
docker push ghcr.io/ratneshdagli/all-crawl-system:lite
```

(Log in first with `docker login ghcr.io`.) The `full` target is several GB.

## 4. A release on GitHub

Tag the version and write what changed. Attach nothing secret; the source archive is enough.
