import asyncio
import base64
import json
import os
import shutil
import subprocess
import sys
from typing import Any, Dict, List

import decky_plugin

try:
    from settings import SettingsManager
except ModuleNotFoundError:
    from decky_loader.settings import SettingsManager


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8888
SERVICE_NAME = "decky-web-server.service"


def _safe_name(name: str) -> str:
    name = (name or "").strip().strip("/\\")
    if not name:
        raise ValueError("Site name is required")
    if "/" in name or "\\" in name:
        raise ValueError("Site name must be a single folder name")
    if name in (".", ".."):
        raise ValueError("Invalid site name")
    # allow simple names (letters, numbers, ._-)
    for ch in name:
        if not (ch.isalnum() or ch in ("-", "_", ".")):
            raise ValueError("Site name may only contain letters, numbers, '.', '-' and '_'")
    return name


class Plugin:
    settings: SettingsManager
    server_process: subprocess.Popen | None = None
    _tasks: List[asyncio.Task]

    @staticmethod
    def _plugin_dir() -> str:
        return decky_plugin.DECKY_PLUGIN_DIR

    @staticmethod
    def _settings_dir() -> str:
        return decky_plugin.DECKY_PLUGIN_SETTINGS_DIR

    @staticmethod
    def _root_dir() -> str:
        root = os.path.join(Plugin._settings_dir(), "sites")
        os.makedirs(root, exist_ok=True)
        return root

    @staticmethod
    def _config_path() -> str:
        return os.path.join(Plugin._settings_dir(), "server.json")

    @staticmethod
    def _load_config() -> Dict[str, Any]:
        cfg = {"host": DEFAULT_HOST, "port": DEFAULT_PORT}
        path = Plugin._config_path()
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    if isinstance(data.get("host"), str) and data["host"].strip():
                        cfg["host"] = data["host"].strip()
                    if isinstance(data.get("port"), int) and 1 <= data["port"] <= 65535:
                        cfg["port"] = data["port"]
            except Exception as e:
                decky_plugin.logger.error(f"Failed to read server config: {e}")
        return cfg

    @staticmethod
    def _save_config(cfg: Dict[str, Any]) -> None:
        os.makedirs(Plugin._settings_dir(), exist_ok=True)
        with open(Plugin._config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)

    @staticmethod
    def _host() -> str:
        return Plugin._load_config().get("host", DEFAULT_HOST)

    @staticmethod
    def _port() -> int:
        return int(Plugin._load_config().get("port", DEFAULT_PORT))

    @staticmethod
    def _base_url() -> str:
        host = Plugin._host()
        display_host = "localhost" if host in ("0.0.0.0", "127.0.0.1") else host
        return f"http://{display_host}:{Plugin._port()}"

    @staticmethod
    def _resolve_site_path(site: str, relative_path: str = "") -> str:
        site_name = _safe_name(site)
        root = os.path.realpath(Plugin._root_dir())
        base = os.path.realpath(os.path.join(root, site_name))
        # base may not exist yet for create operations; check against joined normalized path
        rel = (relative_path or "").replace("\\", "/").lstrip("/")
        target = os.path.realpath(os.path.join(os.path.join(root, site_name), rel))
        if not (target == base or target.startswith(base + os.sep)):
            raise ValueError("Invalid path")
        return target

    @staticmethod
    def _site_dir(site: str) -> str:
        return Plugin._resolve_site_path(site, "")

    # ------------------------- lifecycle -------------------------

    @classmethod
    async def _main(cls, *args, **kwargs):
        cls._tasks = []
        decky_plugin.logger.info("Decky Web Server: starting")
        os.makedirs(Plugin._root_dir(), exist_ok=True)
        Plugin._migrate_legacy_sites()
        try:
            Plugin._ensure_service()
        except Exception as e:
            decky_plugin.logger.error(f"Decky Web Server: failed to ensure systemd service: {e}")
        # Fallback in-process server (harmless if service already bound the port)
        cls._tasks.append(asyncio.create_task(Plugin._run_server_process(), name="decky-web-server"))

    @classmethod
    async def _unload(cls, *args, **kwargs):
        decky_plugin.logger.info("Decky Web Server: unloading")
        for task in getattr(cls, "_tasks", []):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        Plugin._stop_server_process()
        decky_plugin.logger.info("Decky Web Server: unloaded")

    @classmethod
    async def _uninstall(cls, *args, **kwargs):
        # Best-effort: stop and remove service. Keep site data.
        try:
            subprocess.run(["systemctl", "disable", "--now", SERVICE_NAME], check=False)
        except Exception:
            pass
        try:
            service_path = f"/etc/systemd/system/{SERVICE_NAME}"
            if os.path.exists(service_path):
                os.remove(service_path)
                subprocess.run(["systemctl", "daemon-reload"], check=False)
        except Exception as e:
            decky_plugin.logger.error(f"Failed to remove service: {e}")

    @classmethod
    async def _migration(cls, *args, **kwargs):
        # Reserved for future migrations
        return

    # ------------------------- server/service -------------------------

    @staticmethod
    def _server_script() -> str:
        # server.py is shipped at plugin root
        return os.path.join(Plugin._plugin_dir(), "server.py")

    @staticmethod
    def _service_env() -> Dict[str, str]:
        env = os.environ.copy()
        cfg = Plugin._load_config()
        env["DWS_HOST"] = str(cfg.get("host", DEFAULT_HOST))
        env["DWS_PORT"] = str(cfg.get("port", DEFAULT_PORT))
        env["DWS_ROOT"] = Plugin._root_dir()
        env["DECKY_PLUGIN_SETTINGS_DIR"] = Plugin._settings_dir()
        return env

    @staticmethod
    def _ensure_service() -> None:
        server_py = Plugin._server_script()
        if not os.path.exists(server_py):
            decky_plugin.logger.error(f"Server script not found: {server_py}")
            return

        service_path = f"/etc/systemd/system/{SERVICE_NAME}"
        cfg = Plugin._load_config()
        host = str(cfg.get("host", DEFAULT_HOST))
        port = int(cfg.get("port", DEFAULT_PORT))
        root = Plugin._root_dir()
        settings_dir = Plugin._settings_dir()

        service = f"""[Unit]
Description=Decky Web Server (static sites for Decky plugins)
After=network.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 {server_py}
WorkingDirectory={Plugin._plugin_dir()}
Environment=DWS_HOST={host}
Environment=DWS_PORT={port}
Environment=DWS_ROOT={root}
Environment=DECKY_PLUGIN_SETTINGS_DIR={settings_dir}
Restart=on-failure
RestartSec=2
User=root

[Install]
WantedBy=multi-user.target
"""

        needs_reload = False
        if not os.path.exists(service_path):
            with open(service_path, "w", encoding="utf-8") as f:
                f.write(service)
            needs_reload = True
            decky_plugin.logger.info(f"Installed {SERVICE_NAME}")
        else:
            try:
                with open(service_path, "r", encoding="utf-8") as f:
                    existing = f.read()
            except Exception:
                existing = ""
            if existing != service:
                with open(service_path, "w", encoding="utf-8") as f:
                    f.write(service)
                needs_reload = True
                decky_plugin.logger.info(f"Updated {SERVICE_NAME}")

        if needs_reload:
            subprocess.run(["systemctl", "daemon-reload"], check=False)
            subprocess.run(["systemctl", "enable", SERVICE_NAME], check=False)

        # Always (re)start to apply config
        subprocess.run(["systemctl", "restart", SERVICE_NAME], check=False)
        decky_plugin.logger.info(f"{SERVICE_NAME} ensured (host={host} port={port} root={root})")

    @classmethod
    async def _run_server_process(cls):
        """Fallback in-process managed server (useful when systemd is unavailable)."""
        server_py = Plugin._server_script()
        if not os.path.exists(server_py):
            decky_plugin.logger.error(f"Server script not found: {server_py}")
            return
        env = Plugin._service_env()
        python = "/usr/bin/python3"
        if not os.path.exists(python):
            python = shutil.which("python3") or shutil.which("python") or "/usr/bin/python3"
        # Never use the Decky Loader binary as the Python interpreter (fork bomb)
        if "PluginLoader" in os.path.basename(python):
            python = "/usr/bin/python3"
        try:
            cls.server_process = subprocess.Popen(
                [python, server_py],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.STDOUT,
            )
            decky_plugin.logger.info(f"Fallback web server started (pid={cls.server_process.pid})")
            while True:
                if cls.server_process.poll() is not None:
                    # Exited (often because systemd-owned instance is already on the port). That's fine.
                    decky_plugin.logger.info(
                        f"Fallback web server exited with code {cls.server_process.returncode}"
                    )
                    break
                await asyncio.sleep(5)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            decky_plugin.logger.error(f"Fallback web server failed: {e}")
        finally:
            Plugin._stop_server_process()

    @classmethod
    def _stop_server_process(cls):
        proc = getattr(cls, "server_process", None)
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
        cls.server_process = None

    @staticmethod
    def _migrate_legacy_sites():
        """Migrate legacy per-site folders into the sites root.

        Previously some plugins stored data under <settings_dir>/<site>.
        New layout uses <settings_dir>/sites/<site>. We only move known legacy
        folders that look like site content and do not conflict.
        """
        settings_dir = Plugin._settings_dir()
        root = Plugin._root_dir()
        legacy_names = ("decky-romm", "romm")
        for name in legacy_names:
            src = os.path.join(settings_dir, name)
            dst = os.path.join(root, name)
            try:
                if not os.path.isdir(src):
                    continue
                # skip if it's the sites root itself or already migrated
                if os.path.realpath(src) == os.path.realpath(root):
                    continue
                if os.path.exists(dst):
                    continue
                shutil.move(src, dst)
                decky_plugin.logger.info(f"Migrated legacy site '{name}' to {dst}")
            except Exception as e:
                decky_plugin.logger.error(f"Failed to migrate legacy site '{name}': {e}")

    # ------------------------- public API -------------------------

    async def get_server_info(self):
        cfg = Plugin._load_config()
        host = cfg.get("host", DEFAULT_HOST)
        port = cfg.get("port", DEFAULT_PORT)
        display_host = "localhost" if host in ("0.0.0.0", "127.0.0.1") else host
        return {
            "success": True,
            "host": host,
            "port": port,
            "url": f"http://{display_host}:{port}",
            "root": Plugin._root_dir(),
            "service": SERVICE_NAME,
        }

    async def list_sites(self):
        root = Plugin._root_dir()
        sites = []
        for name in sorted(os.listdir(root)):
            full = os.path.join(root, name)
            if os.path.isdir(full):
                sites.append({
                    "name": name,
                    "path": full,
                    "url": f"{Plugin._base_url()}/{name}/",
                })
        return {"success": True, "sites": sites}

    async def create_site(self, name: str):
        try:
            site_dir = Plugin._site_dir(name)
            os.makedirs(site_dir, exist_ok=True)
            site_name = _safe_name(name)
            return {
                "success": True,
                "name": site_name,
                "path": site_dir,
                "url": f"{Plugin._base_url()}/{site_name}/",
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def delete_site(self, name: str):
        try:
            site_name = _safe_name(name)
            site_dir = Plugin._site_dir(site_name)
            root = os.path.realpath(Plugin._root_dir())
            if os.path.realpath(site_dir) == root:
                return {"success": False, "error": "Refusing to delete sites root"}
            if os.path.exists(site_dir):
                shutil.rmtree(site_dir)
            return {"success": True, "name": site_name}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def list_files(self, site: str, relative_path: str = ""):
        try:
            base = Plugin._resolve_site_path(site, relative_path)
            if not os.path.exists(base):
                return {"success": True, "files": []}
            if os.path.isfile(base):
                return {"success": True, "files": [os.path.basename(base)]}
            out = []
            for dirpath, dirnames, filenames in os.walk(base):
                dirnames.sort()
                filenames.sort()
                for fn in filenames:
                    full = os.path.join(dirpath, fn)
                    rel = os.path.relpath(full, Plugin._site_dir(site)).replace(os.sep, "/")
                    out.append(rel)
            return {"success": True, "files": out}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def write_file(self, site: str, relative_path: str, content: str, encoding: str = "utf-8"):
        """Write a text file into a site's folder. Creates parent dirs as needed."""
        try:
            if not relative_path or not str(relative_path).strip():
                return {"success": False, "error": "relative_path is required"}
            target = Plugin._resolve_site_path(site, relative_path)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding=encoding) as f:
                f.write(content if content is not None else "")
            return {"success": True, "path": target}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def write_binary(self, site: str, relative_path: str, content_base64: str):
        """Write a binary file (base64 content) into a site's folder."""
        try:
            if not relative_path or not str(relative_path).strip():
                return {"success": False, "error": "relative_path is required"}
            target = Plugin._resolve_site_path(site, relative_path)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            data = base64.b64decode(content_base64 or "")
            with open(target, "wb") as f:
                f.write(data)
            return {"success": True, "path": target, "size": len(data)}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def read_file(self, site: str, relative_path: str, encoding: str = "utf-8"):
        try:
            target = Plugin._resolve_site_path(site, relative_path)
            with open(target, "r", encoding=encoding) as f:
                return {"success": True, "content": f.read()}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def install_files(self, site: str, files: list, clean: bool = False):
        """Bulk-install files into a site.

        Each file item: {"path": "index.html", "content": "...", "base64": false}
        Set base64=true for binary content (content should be base64-encoded).
        When clean=true, existing site contents are removed before writing.
        """
        try:
            site_name = _safe_name(site)
            site_dir = Plugin._site_dir(site_name)
            if clean and os.path.exists(site_dir):
                shutil.rmtree(site_dir)
            os.makedirs(site_dir, exist_ok=True)

            written = []
            for item in (files or []):
                if not isinstance(item, dict):
                    continue
                rel = str(item.get("path") or "").strip()
                if not rel:
                    continue
                target = Plugin._resolve_site_path(site_name, rel)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                if item.get("base64"):
                    data = base64.b64decode(item.get("content") or "")
                    with open(target, "wb") as f:
                        f.write(data)
                else:
                    content = item.get("content")
                    if content is None:
                        content = ""
                    with open(target, "w", encoding=item.get("encoding") or "utf-8") as f:
                        f.write(str(content))
                written.append(rel.replace("\\", "/").lstrip("/"))

            return {
                "success": True,
                "name": site_name,
                "path": site_dir,
                "url": f"{Plugin._base_url()}/{site_name}/",
                "files": written,
                "count": len(written),
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def delete_file(self, site: str, relative_path: str = ""):
        try:
            site_name = _safe_name(site)
            target = Plugin._resolve_site_path(site_name, relative_path)
            site_dir = Plugin._site_dir(site_name)
            if os.path.realpath(target) == os.path.realpath(site_dir):
                return {"success": False, "error": "Refusing to delete site root; use delete_site"}
            if not os.path.exists(target):
                return {"success": True, "deleted": False}
            if os.path.isdir(target):
                shutil.rmtree(target)
            else:
                os.remove(target)
            return {"success": True, "deleted": True}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def get_site_path(self, name: str):
        try:
            site_name = _safe_name(name)
            return {"success": True, "name": site_name, "path": Plugin._site_dir(site_name), "url": f"{Plugin._base_url()}/{site_name}/"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def set_server_config(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT):
        try:
            host = (host or DEFAULT_HOST).strip() or DEFAULT_HOST
            port = int(port)
            if not (1 <= port <= 65535):
                return {"success": False, "error": "Port must be between 1 and 65535"}
            cfg = {"host": host, "port": port}
            Plugin._save_config(cfg)
            # Re-apply service and restart fallback
            try:
                Plugin._ensure_service()
            except Exception as e:
                decky_plugin.logger.error(f"Failed to reconfigure service: {e}")
            Plugin._stop_server_process()
            return {"success": True, **(await self.get_server_info())}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def start_server(self):
        """Start the web server (service if available, otherwise fallback process)."""
        try:
            os.makedirs(Plugin._root_dir(), exist_ok=True)
            service_error = None
            try:
                subprocess.run(["systemctl", "start", SERVICE_NAME], check=False)
                active = subprocess.run(["systemctl", "is-active", SERVICE_NAME], capture_output=True, text=True)
                is_active = (active.stdout or "").strip() == "active"
            except Exception as e:
                service_error = str(e)
                is_active = False

            if not is_active:
                proc = getattr(Plugin, "server_process", None)
                if proc is None or proc.poll() is not None:
                    python = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else (shutil.which("python3") or "python3")
                    if "PluginLoader" in os.path.basename(python):
                        python = "/usr/bin/python3"
                    Plugin.server_process = subprocess.Popen(
                        [python, Plugin._server_script()],
                        env=Plugin._service_env(),
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.STDOUT,
                    )

            info = await self.get_server_info()
            info["success"] = True
            info["service_error"] = service_error
            info["service_active"] = is_active
            return info
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def install_server(self):
        """Install/enable/start the web server service (best-effort) and return status."""
        try:
            os.makedirs(Plugin._root_dir(), exist_ok=True)
            service_error = None
            try:
                Plugin._ensure_service()
            except Exception as e:
                service_error = str(e)
                decky_plugin.logger.error(f"Install server failed: {e}")

            # Start fallback server if systemd service is not active.
            try:
                active = subprocess.run(["systemctl", "is-active", SERVICE_NAME], capture_output=True, text=True)
                is_active = (active.stdout or "").strip() == "active"
            except Exception:
                is_active = False

            if not is_active:
                proc = getattr(Plugin, "server_process", None)
                if proc is None or proc.poll() is not None:
                    python = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else (shutil.which("python3") or "python3")
                    if "PluginLoader" in os.path.basename(python):
                        python = "/usr/bin/python3"
                    Plugin.server_process = subprocess.Popen(
                        [python, Plugin._server_script()],
                        env=Plugin._service_env(),
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.STDOUT,
                    )

            info = await self.get_server_info()
            info["success"] = True
            info["service_error"] = service_error
            info["service_active"] = is_active
            return info
        except Exception as e:
            return {"success": False, "error": str(e)}

