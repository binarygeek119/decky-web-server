# Decky Web Server

A Decky Loader plugin that hosts a local static web server for other Steam Deck plugins.

It is based on the plugin structure/work from [decky-chromium](https://github.com/binarygeek119/decky-chromium) and reuses its Decky plugin/service patterns.

## What it does

- Runs a local static web server on boot (via a `systemd` service).
- Serves a shared **sites root** directory.
- Each top-level folder inside the sites root becomes a subfolder/route on the web server.
- Exposes an API other plugins can use to install/update web content (HTML/CSS/JS/images/etc.).

## Defaults

- Bind host: `127.0.0.1`
- Port: `8888`
- Sites root: `<DECKY_PLUGIN_SETTINGS_DIR>/sites`
- Base URL: `http://localhost:8888/`
- Systemd service: `decky-web-server.service`

Example: a site folder named `my-plugin` is served at:

```
http://localhost:8888/my-plugin/
```

## Folder layout

```
<DECKY_PLUGIN_SETTINGS_DIR>/
  server.json          # server config (host/port)
  sites/               # web server root
    my-plugin/         # served at /my-plugin/
      index.html
      app.js
      style.css
    another-plugin/    # served at /another-plugin/
      index.html
```

## Plugin API (Decky backend methods)

Other plugins can call these methods on the `decky-web-server` plugin backend.

### Methods

- `get_server_info()`  
  Returns server URL, host, port, root path, and service name.

- `list_sites()`  
  Lists site folders under the sites root.

- `create_site(name)`  
  Creates a site folder (idempotent).

- `delete_site(name)`  
  Deletes a site folder and its contents.

- `list_files(site, relative_path="")`  
  Lists files in a site (recursive).

- `write_file(site, relative_path, content, encoding="utf-8")`  
  Writes a UTF-8 text file (HTML/CSS/JS/JSON/etc.). Creates parent directories as needed.

- `write_binary(site, relative_path, content_base64)`  
  Writes a binary file from base64 content (images/fonts/etc.).

- `read_file(site, relative_path, encoding="utf-8")`  
  Reads a text file.

- `delete_file(site, relative_path="")`  
  Deletes a file or subdirectory inside a site.

- `install_files(site, files, clean=false)`  
  Bulk-writes files in one call.  
  `files` items: `{ "path": "index.html", "content": "...", "base64": false }`

- `set_server_config(host="127.0.0.1", port=8888)`  
  Updates host/port, rewrites the systemd service, and restarts it.

### Example (from another plugin frontend)

```js
// Create a site and install files
const site = "my-plugin";

await callPluginMethod("create_site", { name: site }); // if calling this plugin's own backend

await callPluginMethod("install_files", {
  site,
  clean: true,
  files: [
    { path: "index.html", content: "<!doctype html><html><head><link rel='stylesheet' href='style.css'></head><body><h1>Hello</h1><script src='app.js'></script></body></html>" },
    { path: "style.css", content: "body{font-family:sans-serif;background:#111;color:#eee}" },
    { path: "app.js", content: "console.log('hello from my-plugin');" }
  ]
});
```

> Note: How cross-plugin backend calls are made depends on Decky Loader's API. If cross-plugin calls are not available in your environment, use the local HTTP API below (recommended for backend-to-backend integration).

## Local HTTP API (for easy integration)

The web server also exposes a small local management API:

- `GET /__decky_web_server__/health`
- `GET /__decky_web_server__/sites`
- `GET /__decky_web_server__/info`
- `POST /__decky_web_server__/api`

### HTTP API examples

Write a text file:

```bash
curl -s http://localhost:8888/__decky_web_server__/api \
  -H 'Content-Type: application/json' \
  -d '{
    "action": "write_file",
    "site": "my-plugin",
    "path": "index.html",
    "content": "<h1>Hello</h1>"
  }'
```

Write a binary file (base64):

```bash
curl -s http://localhost:8888/__decky_web_server__/api \
  -H 'Content-Type: application/json' \
  -d '{
    "action": "write_file",
    "site": "my-plugin",
    "path": "logo.png",
    "base64": true,
    "content": "<BASE64_DATA>"
  }'
```

Create/list/delete:

```json
{"action":"create_site","site":"my-plugin"}
{"action":"list_sites"}
{"action":"list_files","site":"my-plugin"}
{"action":"delete_file","site":"my-plugin","path":"old.js"}
{"action":"delete_site","site":"my-plugin"}
```

## Python example (from another Decky plugin backend)

```python
import json, urllib.request

def dws(action, **payload):
    body = json.dumps({"action": action, **payload}).encode("utf-8")
    req = urllib.request.Request(
        "http://127.0.0.1:8888/__decky_web_server__/api",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))

# Install web assets
dws("create_site", site="my-plugin")
dws("write_file", site="my-plugin", path="index.html", content="<!doctype html><h1>Hello</h1>")
dws("write_file", site="my-plugin", path="app.js", content="console.log('hi')")
```

## Development

```bash
pnpm install
pnpm run build
```

The Python backend (`main.py` / `server.py`) runs directly in Decky Loader.

## Notes

- The service is installed/enabled on plugin load so the web server starts on boot.
- Site files are stored under the Decky plugin settings directory so they persist across plugin updates.
- The server is static-only (no server-side execution).
