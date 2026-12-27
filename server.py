#!/usr/bin/env python3
"""
Simple static web server for Decky Web Server plugin.

Serves files from a sites root directory. Each top-level folder is a "site"
that other plugins can own (e.g. /my-plugin/index.html).

Environment variables:
  DWS_HOST            Bind host (default: 127.0.0.1)
  DWS_PORT            Bind port (default: 8888)
  DWS_ROOT            Sites root directory (default: <settings_dir>/sites)
  DECKY_PLUGIN_SETTINGS_DIR  Used to derive default root when DWS_ROOT is unset
"""

from __future__ import annotations

import json
import mimetypes
import os
import posixpath
import sys
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse


def _default_root() -> str:
    settings_dir = os.environ.get("DECKY_PLUGIN_SETTINGS_DIR")
    if settings_dir:
        return os.path.join(settings_dir, "sites")
    return os.path.join(os.path.expanduser("~"), ".local", "share", "decky-web-server", "sites")


HOST = os.environ.get("DWS_HOST", "127.0.0.1")
PORT = int(os.environ.get("DWS_PORT", "8888"))
ROOT = os.path.abspath(os.environ.get("DWS_ROOT", _default_root()))


def ensure_root() -> str:
    os.makedirs(ROOT, exist_ok=True)
    return ROOT


class SiteHandler(SimpleHTTPRequestHandler):
    # Serve from ROOT
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def log_message(self, fmt: str, *args) -> None:
        # Quiet by default; uncomment for debugging.
        # sys.stderr.write("[decky-web-server] " + (fmt % args) + "\n")
        pass

    def end_headers(self) -> None:
        # Allow local apps/pages to fetch resources.
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS, POST")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS, POST")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/__decky_web_server__/health":
            self._send_json({"ok": True, "root": ROOT, "host": HOST, "port": PORT})
            return
        if parsed.path == "/__decky_web_server__/sites":
            self._send_json({"ok": True, "sites": self._list_sites()})
            return
        if parsed.path == "/__decky_web_server__/info":
            self._send_json({"ok": True, "root": ROOT, "host": HOST, "port": PORT, "sites": self._list_sites()})
            return
        return super().do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/__decky_web_server__/api":
            self._send_json({"ok": False, "error": "Not found"}, status=404)
            return
        try:
            length = int(self.headers.get("Content-Length") or "0")
            body = self.rfile.read(length) if length > 0 else b"{}"
            data = json.loads(body.decode("utf-8") or "{}")
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object")
            result = self._handle_api(data)
            status = 200 if result.get("ok") else 400
            self._send_json(result, status=status)
        except Exception as e:
            self._send_json({"ok": False, "error": str(e)}, status=400)

    def _safe_site(self, name: str) -> str:
        name = (name or "").strip().strip("/\\")
        if not name or "/" in name or "\\" in name or name in (".", ".."):
            raise ValueError("Invalid site name")
        for ch in name:
            if not (ch.isalnum() or ch in ("-", "_", ".")):
                raise ValueError("Invalid site name")
        return name

    def _safe_target(self, site: str, relative_path: str = "") -> str:
        site = self._safe_site(site)
        base = os.path.realpath(os.path.join(ROOT, site))
        rel = (relative_path or "").replace("\\", "/").lstrip("/")
        target = os.path.realpath(os.path.join(ROOT, site, rel))
        if not (target == base or target.startswith(base + os.sep)):
            raise ValueError("Invalid path")
        return target

    def _handle_api(self, data: dict) -> dict:
        action = str(data.get("action") or "").strip()
        if action == "info":
            return {"ok": True, "root": ROOT, "host": HOST, "port": PORT, "sites": self._list_sites()}
        if action == "list_sites":
            return {"ok": True, "sites": self._list_sites()}
        if action == "create_site":
            site = self._safe_site(str(data.get("site") or ""))
            path = os.path.join(ROOT, site)
            os.makedirs(path, exist_ok=True)
            return {"ok": True, "site": site, "path": path, "url": f"http://{HOST}:{PORT}/{site}/"}
        if action == "delete_site":
            site = self._safe_site(str(data.get("site") or ""))
            path = os.path.join(ROOT, site)
            if os.path.exists(path):
                import shutil
                shutil.rmtree(path)
            return {"ok": True, "site": site}
        if action == "write_file":
            site = self._safe_site(str(data.get("site") or ""))
            rel = str(data.get("path") or "").strip()
            if not rel:
                raise ValueError("path is required")
            target = self._safe_target(site, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if data.get("base64"):
                import base64
                raw = base64.b64decode(data.get("content") or "")
                with open(target, "wb") as f:
                    f.write(raw)
            else:
                content = data.get("content")
                if content is None:
                    content = ""
                with open(target, "w", encoding=str(data.get("encoding") or "utf-8")) as f:
                    f.write(str(content))
            return {"ok": True, "site": site, "path": rel.replace("\\", "/").lstrip("/")}
        if action == "delete_file":
            site = self._safe_site(str(data.get("site") or ""))
            rel = str(data.get("path") or "").strip()
            target = self._safe_target(site, rel)
            base = os.path.realpath(os.path.join(ROOT, site))
            if os.path.realpath(target) == base:
                raise ValueError("Refusing to delete site root")
            if os.path.exists(target):
                if os.path.isdir(target):
                    import shutil
                    shutil.rmtree(target)
                else:
                    os.remove(target)
            return {"ok": True}
        if action == "list_files":
            site = self._safe_site(str(data.get("site") or ""))
            rel = str(data.get("path") or "")
            base = self._safe_target(site, rel)
            if not os.path.exists(base):
                return {"ok": True, "files": []}
            if os.path.isfile(base):
                return {"ok": True, "files": [os.path.basename(base)]}
            out = []
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames.sort(); filenames.sort()
                for fn in filenames:
                    full = os.path.join(dirpath, fn)
                    out.append(os.path.relpath(full, os.path.join(ROOT, site)).replace(os.sep, "/"))
            return {"ok": True, "files": out}
        raise ValueError(f"Unknown action: {action}")

    def do_HEAD(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/__decky_web_server__/"):
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.end_headers()
            return
        return super().do_HEAD()

    def _list_sites(self):
        ensure_root()
        sites = []
        try:
            for name in sorted(os.listdir(ROOT)):
                full = os.path.join(ROOT, name)
                if os.path.isdir(full):
                    sites.append({
                        "name": name,
                        "path": full,
                        "url": f"http://{HOST}:{PORT}/{name}/",
                    })
        except Exception:
            pass
        return sites

    def _send_json(self, obj, status: int = 200) -> None:
        payload = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def translate_path(self, path: str) -> str:
        # Based on SimpleHTTPRequestHandler.translate_path but rooted at ROOT and
        # hardened against path traversal.
        parsed = urlparse(path)
        path = parsed.path
        path = unquote(path)
        path = posixpath.normpath(path)
        parts = [p for p in path.split("/") if p and p not in (".", "..")]
        result = ROOT
        for part in parts:
            if os.path.dirname(part):
                continue
            result = os.path.join(result, part)
        return result

    # Ensure correct content types for common web assets (some systems lack js/wasm mappings)
    def guess_type(self, path: str) -> str:
        base, ext = posixpath.splitext(path)
        ext = ext.lower()
        overrides = {
            ".js": "text/javascript",
            ".mjs": "text/javascript",
            ".css": "text/css",
            ".json": "application/json",
            ".wasm": "application/wasm",
            ".svg": "image/svg+xml",
            ".html": "text/html",
            ".htm": "text/html",
            ".map": "application/json",
        }
        if ext in overrides:
            return overrides[ext]
        guessed = mimetypes.guess_type(path)[0]
        return guessed or "application/octet-stream"


def main() -> None:
    ensure_root()
    mimetypes.init()
    server = ThreadingHTTPServer((HOST, PORT), SiteHandler)
    print(f"[decky-web-server] serving {ROOT} at http://{HOST}:{PORT}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
