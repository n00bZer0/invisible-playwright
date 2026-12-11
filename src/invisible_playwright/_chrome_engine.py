"""Zero-CDP stealth launcher for MotoX / Camouwolf Chrome inside invisible_playwright."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse


def resolve_chrome_executable(binary_path: Optional[str] = None) -> str:
    candidates: List[str] = []
    if binary_path:
        candidates.append(str(binary_path))
    if os.environ.get("CAMOUWOLF_BIN"):
        candidates.append(os.environ["CAMOUWOLF_BIN"])
    home_cw = str(Path.home() / ".cache" / "camouwolf" / "browsers" / "official" / "158.0.8127.36-alpha.1-87495584")
    candidates.extend([
        f"{home_cw}/camouwolf",
        f"{home_cw}/chrome",
        "/root/.cache/camouwolf/browsers/official/158.0.8127.36-alpha.1-87495584/camouwolf",
        "/root/.cache/camouwolf/browsers/official/158.0.8127.36-alpha.1-87495584/chrome",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
    ])
    for c in candidates:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    raise FileNotFoundError(f"No MotoX/Chrome binary found in: {candidates}")


class ChromeStealthPage:
    def __init__(self, browser: "ChromeStealthBrowser") -> None:
        self._browser = browser
        self._url = "about:blank"

    @property
    def url(self) -> str:
        return self._url

    @property
    def main_frame(self) -> "ChromeStealthPage":
        return self

    def on(self, event: str, handler: Any) -> None:
        pass

    def once(self, event: str, handler: Any) -> None:
        pass

    def evaluate(self, *_: Any, **__: Any) -> None:
        return None

    def goto(self, url: str, **_: Any) -> None:
        self._url = url
        self._browser._ensure_started(initial_url=url)

    def wait_for_timeout(self, ms: float) -> None:
        time.sleep(max(0.0, ms / 1000.0))

    def is_closed(self) -> bool:
        return not self._browser.is_connected()

    def close(self) -> None:
        pass


class ChromeStealthContext:
    def __init__(self, browser: "ChromeStealthBrowser") -> None:
        self._browser = browser
        self._pages: List[ChromeStealthPage] = []

    @property
    def browser(self) -> "ChromeStealthBrowser":
        return self._browser

    def is_connected(self) -> bool:
        return self._browser.is_connected()

    @property
    def pages(self) -> List[ChromeStealthPage]:
        if not self._browser.is_connected():
            return []
        return self._pages

    def on(self, event: str, handler: Any) -> None:
        pass

    def once(self, event: str, handler: Any) -> None:
        pass

    def new_page(self) -> ChromeStealthPage:
        p = ChromeStealthPage(self._browser)
        self._pages.append(p)
        return p

    def add_init_script(self, *_: Any, **__: Any) -> None:
        # Intentionally no-op: C++ CAMOU_CONFIG handles stealth without JS shims
        pass

    def close(self) -> None:
        self._browser.close()


class ChromeStealthBrowser:
    """Playwright-compatible zero-CDP handle for MotoX / Camouwolf Chrome."""

    def __init__(
        self,
        *,
        executable_path: str,
        profile_dir: Optional[Path],
        proxy: Optional[Dict[str, str]],
        timezone: str,
        locale: str,
        width: int = 1920,
        height: int = 1080,
        extra_args: Optional[List[str]] = None,
        chrome_config: Optional[Dict[str, Any]] = None,
    ) -> None:
        self._executable = executable_path
        self._temp_dir: Optional[Path] = None
        if profile_dir is not None:
            self._user_data_dir = Path(profile_dir)
            self._user_data_dir.mkdir(parents=True, exist_ok=True)
        else:
            self._temp_dir = Path(tempfile.mkdtemp(prefix="invpw_chrome_"))
            self._user_data_dir = self._temp_dir
        self._proxy = proxy
        self._timezone = timezone
        self._locale = locale
        self._width = width
        self._height = height
        self._extra_args = list(extra_args or [])
        self._chrome_config = dict(chrome_config or {})
        self._proc: Optional[subprocess.Popen] = None
        self._default_ctx = ChromeStealthContext(self)

    def _build_env(self) -> Dict[str, str]:
        env = os.environ.copy()
        if self._timezone:
            env["TZ"] = self._timezone
        if self._locale:
            env["LANG"] = f"{self._locale.replace('-', '_')}.UTF-8"
        cfg = dict(self._chrome_config)
        cfg.setdefault("userAgentData.brand", "Google Chrome")
        if self._timezone:
            cfg.setdefault("timezone", self._timezone)
        if self._locale:
            cfg.setdefault("locale:intl", self._locale)
        if self._proxy and self._proxy.get("server") and self._proxy.get("username"):
            parsed = urlparse(self._proxy["server"])
            if parsed.scheme.startswith("socks") and parsed.hostname and parsed.port:
                creds = dict(cfg.get("proxy:socks5Credentials") or {})
                creds[f"{parsed.hostname}:{parsed.port}"] = {
                    "username": str(self._proxy["username"]),
                    "password": str(self._proxy.get("password") or ""),
                }
                cfg["proxy:socks5Credentials"] = creds
        cfg_json = json.dumps(cfg, separators=(",", ":"))
        # Split into 30KB chunks if needed (Camouwolf reads CAMOU_CONFIG_1..N or CAMOU_CONFIG)
        if len(cfg_json) <= 30000:
            env["CAMOU_CONFIG"] = cfg_json
        else:
            for i in range(0, len(cfg_json), 30000):
                env[f"CAMOU_CONFIG_{i // 30000 + 1}"] = cfg_json[i : i + 30000]
        return env

    def _ensure_started(self, initial_url: Optional[str] = None) -> None:
        if self._proc is not None and self._proc.poll() is None:
            if initial_url:
                subprocess.Popen(
                    [self._executable, f"--user-data-dir={self._user_data_dir}", initial_url],
                    env=self._build_env(),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            return

        cmd = [
            self._executable,
            f"--user-data-dir={self._user_data_dir}",
            f"--window-size={self._width},{self._height}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
        ]
        if self._proxy and self._proxy.get("server"):
            cmd.append(f"--proxy-server={self._proxy['server']}")
            parsed_p = urlparse(self._proxy["server"])
            excludes = ["EXCLUDE 127.0.0.1"]
            if parsed_p.hostname and parsed_p.hostname != "127.0.0.1":
                excludes.append(f"EXCLUDE {parsed_p.hostname}")
            cmd.append(f"--host-resolver-rules=MAP * ~NOTFOUND , {' , '.join(excludes)}")
            cmd.append("--force-webrtc-ip-handling-policy=disable_non_proxied_udp")
        if self._locale:
            cmd.append(f"--lang={self._locale}")
        if hasattr(os, "geteuid") and os.geteuid() == 0 and "--no-sandbox" not in cmd:
            cmd.append("--no-sandbox")
        if os.name == "posix" and self._chrome_config.get("webGl:renderer"):
            for gl_flag in ("--enable-webgl", "--ignore-gpu-blocklist", "--use-gl=angle", "--use-angle=swiftshader"):
                if gl_flag not in cmd:
                    cmd.append(gl_flag)
        for a in self._extra_args:
            if a not in cmd:
                cmd.append(a)
        if initial_url:
            cmd.append(initial_url)

        self._proc = subprocess.Popen(
            cmd,
            env=self._build_env(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def new_context(self, **_: Any) -> ChromeStealthContext:
        self._ensure_started()
        return self._default_ctx

    def new_page(self) -> ChromeStealthPage:
        return self._default_ctx.new_page()

    def is_connected(self) -> bool:
        return self._proc is None or self._proc.poll() is None

    def close(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        if self._temp_dir is not None and self._temp_dir.exists():
            shutil.rmtree(self._temp_dir, ignore_errors=True)
