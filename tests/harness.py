#!/usr/bin/env python3
"""
VerticalFox — Zero-dependency Firefox 162+ Chrome & Content CSS Test Harness.

Uses Firefox's built-in Marionette protocol (Context.CHROME + Context.CONTENT)
over stdlib TCP sockets to test userChrome.css / userContent.css against an
isolated temporary profile — without touching the user's running Firefox or
requiring macOS Screen Recording / Accessibility permissions.

Usage:
  python3 tests/harness.py                        # Run full suite (baseline dark, custom dark, custom light)
  python3 tests/harness.py --interactive          # Open headed preview window (dark)
  python3 tests/harness.py --interactive --light  # Open headed preview window (light)
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.parse
import zlib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUTPUT_DIR = ROOT / "tests" / "output"
FIREFOX_BIN = Path("/Applications/Firefox.app/Contents/MacOS/firefox")

from cli.verticalfox import install_to_profile  # noqa: E402


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_svg_page(title: str, svg: str, bg: str = "#161722", fg: str = "#e5e7eb") -> str:
    """Create a data:text/html URL with an embedded inline SVG favicon."""
    encoded_svg = urllib.parse.quote(svg.strip(), safe="")
    doc = (
        f"<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title>"
        f"<link rel='icon' type='image/svg+xml' href='data:image/svg+xml,{encoded_svg}'>"
        f"<style>body{{margin:0;height:100vh;display:grid;place-items:center;"
        f"font:600 22px system-ui;background:{bg};color:{fg};}}</style>"
        f"</head><body>{html.escape(title)}</body></html>"
    )
    return "data:text/html;charset=utf-8," + urllib.parse.quote(doc, safe="")


def build_sample_tabs(theme: str) -> tuple[list[str], list[str]]:
    """Build 6 pinned tab URLs (Arc-inspired icons) and 4 unpinned tab URLs."""
    is_dark = theme == "dark"
    page_bg = "#141521" if is_dark else "#f1f5f9"
    page_fg = "#cbd5e1" if is_dark else "#334155"
    mono_fg = "#f8fafc" if is_dark else "#0f172a"
    dark_mark = "#0f172a" if is_dark else "#1e293b"

    pinned_specs = [
        (
            "GitHub",
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            f'<path fill="{mono_fg}" d="M12 1.8A10.2 10.2 0 0 0 8.77 21.68c.51.09.7-.22.7-.49v-1.72'
            f'c-2.84.62-3.44-1.37-3.44-1.37-.46-1.18-1.13-1.49-1.13-1.49-.93-.63.07-.62.07-.62'
            f' 1.02.07 1.56 1.05 1.56 1.05.91 1.56 2.39 1.11 2.97.85.09-.66.36-1.11.65-1.37'
            f'-2.27-.26-4.65-1.13-4.65-5.05 0-1.12.4-2.03 1.05-2.74-.1-.26-.46-1.3.1-2.71 0 0 '
            f'.86-.27 2.8 1.05a9.7 9.7 0 0 1 5.1 0c1.94-1.32 2.8-1.05 2.8-1.05.56 1.41.2 2.45.1 2.71'
            f'.65.71 1.05 1.62 1.05 2.74 0 3.93-2.39 4.79-4.66 5.04.37.32.69.94.69 1.89v2.8'
            f'c0 .27.19.59.7.49A10.2 10.2 0 0 0 12 1.8z"/></svg>',
        ),
        (
            "Gmail",
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            '<path fill="#4285F4" d="M3 6.5V18a1.5 1.5 0 0 0 1.5 1.5H6V10l6 4.5L18 10v9.5h1.5A1.5 1.5 0 0 0 21 18V6.5z"/>'
            '<path fill="#EA4335" d="M3 6.5A1.5 1.5 0 0 1 5.4 5.3L12 10.2l6.6-4.9A1.5 1.5 0 0 1 21 6.5v1.6l-9 6.7-9-6.7z"/>'
            '<path fill="#34A853" d="M18 10v9.5h1.5A1.5 1.5 0 0 0 21 18V8.1z"/>'
            '<path fill="#FBBC05" d="M3 8.1V18a1.5 1.5 0 0 0 1.5 1.5H6V10z"/></svg>',
        ),
        (
            "Mail",
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            '<defs><linearGradient id="pm" x1="0" y1="0" x2="1" y2="1">'
            '<stop offset="0%" stop-color="#c4b5fd"/><stop offset="100%" stop-color="#6d28d9"/></linearGradient></defs>'
            '<rect x="2.5" y="4.5" width="19" height="15" rx="3" fill="url(#pm)"/>'
            '<path d="M4.5 7l7.5 6 7.5-6" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
        ),
        (
            "ChatGPT",
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{mono_fg}" stroke-width="1.8">'
            f'<circle cx="12" cy="12" r="4.5"/>'
            f'<circle cx="12" cy="7.5" r="3.6"/><circle cx="15.9" cy="9.8" r="3.6"/>'
            f'<circle cx="15.9" cy="14.2" r="3.6"/><circle cx="12" cy="16.5" r="3.6"/>'
            f'<circle cx="8.1" cy="14.2" r="3.6"/><circle cx="8.1" cy="9.8" r="3.6"/></svg>',
        ),
        (
            "Claude",
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            '<g stroke="#e07a5f" stroke-width="2.1" stroke-linecap="round">'
            '<line x1="12" y1="2.5" x2="12" y2="21.5"/>'
            '<line x1="2.5" y1="12" x2="21.5" y2="12"/>'
            '<line x1="5.3" y1="5.3" x2="18.7" y2="18.7"/>'
            '<line x1="18.7" y1="5.3" x2="5.3" y2="18.7"/>'
            '<line x1="7.5" y1="3.4" x2="16.5" y2="20.6"/>'
            '<line x1="20.6" y1="7.5" x2="3.4" y2="16.5"/>'
            '<line x1="16.5" y1="3.4" x2="7.5" y2="20.6"/>'
            '<line x1="20.6" y1="16.5" x2="3.4" y2="7.5"/></g></svg>',
        ),
        (
            "Linear",
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{dark_mark if not is_dark else "#a5b4fc"}" stroke-width="2.2" stroke-linejoin="round">'
            f'<path d="M5 14l4-7h10l-4 7H5zm2 3l3 2h9l-3-2"/></svg>',
        ),
    ]

    unpinned_specs = [
        (
            "Bookmarks Bar",
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            '<path fill="#2563eb" d="M3 6.5A2 2 0 0 1 5 4.5h4l2 2.2h8A2 2 0 0 1 21 8.7v8.8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
            '<path fill="#60a5fa" d="M3 9.5h18v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>',
        ),
        (
            "Pull Requests · verticalfox",
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            '<path fill="#2563eb" d="M3 6.5A2 2 0 0 1 5 4.5h4l2 2.2h8A2 2 0 0 1 21 8.7v8.8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
            '<circle cx="12" cy="13.5" r="3.2" fill="#fff"/></svg>',
        ),
        (
            "Job search | Engineering",
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            '<rect width="24" height="24" rx="5" fill="#fff"/>'
            '<text x="12" y="16" text-anchor="middle" font-family="sans-serif" font-weight="800" font-size="14" fill="#111">a</text>'
            '<path d="M6 18.2c3.5 2 8.5 2 12 0" fill="none" stroke="#f59e0b" stroke-width="1.8" stroke-linecap="round"/></svg>',
        ),
        (
            "Firefox UserChrome Docs",
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            '<circle cx="12" cy="12" r="9.5" fill="#10b981"/>'
            '<circle cx="12" cy="12" r="4.5" fill="#fff"/></svg>',
        ),
    ]

    pinned_urls = [make_svg_page(t, s, page_bg, page_fg) for t, s in pinned_specs]
    unpinned_urls = [make_svg_page(t, s, page_bg, page_fg) for t, s in unpinned_specs]
    return pinned_urls, unpinned_urls


class MarionetteError(RuntimeError):
    pass


class MarionetteClient:
    """Minimal pure-stdlib Marionette protocol v3 TCP client."""

    def __init__(self, host: str, port: int, timeout: float = 15.0) -> None:
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self._next_id = 1
        self.hello = self._recv()

    def _recv(self) -> Any:
        length_buf = b""
        while b":" not in length_buf:
            chunk = self.sock.recv(1)
            if not chunk:
                raise EOFError("Marionette connection closed unexpectedly")
            length_buf += chunk
        expected = int(length_buf[:-1].decode("ascii"))
        data = b""
        while len(data) < expected:
            chunk = self.sock.recv(expected - len(data))
            if not chunk:
                raise EOFError("Truncated Marionette message")
            data += chunk
        return json.loads(data.decode("utf-8"))

    def cmd(self, name: str, params: dict[str, Any] | None = None) -> Any:
        mid = self._next_id
        self._next_id += 1
        payload = json.dumps([0, mid, name, params or {}]).encode("utf-8")
        self.sock.sendall(f"{len(payload)}:".encode("ascii") + payload)
        resp = self._recv()
        if not isinstance(resp, list) or len(resp) != 4:
            raise MarionetteError(f"Unexpected response for {name}: {resp!r}")
        _, resp_id, err, result = resp
        if resp_id != mid:
            raise MarionetteError(f"Mismatched response id: expected {mid}, got {resp_id}")
        if err is not None:
            raise MarionetteError(f"{name} failed: {err}")
        return result

    def new_session(self) -> Any:
        return self.cmd("WebDriver:NewSession", {})

    def set_context(self, context: str) -> None:
        self.cmd("Marionette:SetContext", {"value": context})

    def exec_script(self, script: str, args: list[Any] | None = None) -> Any:
        res = self.cmd("WebDriver:ExecuteScript", {"script": script, "args": args or []})
        return res.get("value") if isinstance(res, dict) else res

    def set_window_rect(self, width: int, height: int, x: int | None = None, y: int | None = None) -> Any:
        payload: dict[str, Any] = {"width": width, "height": height}
        if x is not None:
            payload["x"] = x
        if y is not None:
            payload["y"] = y
        return self.cmd("WebDriver:SetWindowRect", payload)

    def move_pointer(self, x: int, y: int, duration_ms: int = 40) -> None:
        self.cmd(
            "WebDriver:PerformActions",
            {
                "actions": [
                    {
                        "type": "pointer",
                        "id": "mouse",
                        "parameters": {"pointerType": "mouse"},
                        "actions": [
                            {
                                "type": "pointerMove",
                                "duration": duration_ms,
                                "x": int(round(x)),
                                "y": int(round(y)),
                                "origin": "viewport",
                            }
                        ],
                    }
                ]
            },
        )

    def screenshot_png(self, full: bool = False) -> bytes:
        res = self.cmd("WebDriver:TakeScreenshot", {"full": full})
        b64 = res.get("value", "") if isinstance(res, dict) else ""
        if not b64:
            raise MarionetteError(f"Empty screenshot response: {res!r}")
        return base64.b64decode(b64)

    def navigate(self, url: str) -> None:
        self.cmd("WebDriver:Navigate", {"url": url})

    def close(self) -> None:
        try:
            self.cmd("WebDriver:DeleteSession", {})
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass


def decode_png_rgba(raw: bytes) -> tuple[int, int, bytearray]:
    """Tiny pure-Python PNG decoder (8-bit RGB/RGBA non-interlaced) for diff metrics."""
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Not a valid PNG")
    pos = 8
    width = height = 0
    color_type = 0
    idat = bytearray()
    while pos < len(raw):
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        cdata = raw[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", cdata)
            if bit_depth != 8 or interlace != 0 or color_type not in (2, 6):
                raise ValueError(f"Unsupported PNG format: depth={bit_depth} type={color_type} interlace={interlace}")
        elif ctype == b"IDAT":
            idat.extend(cdata)
        elif ctype == b"IEND":
            break
    bpp = 4 if color_type == 6 else 3
    stride = width * bpp
    decompressed = zlib.decompress(bytes(idat))
    out = bytearray(width * height * 4)
    prev_row = bytearray(stride)
    in_pos = 0
    for y in range(height):
        filt = decompressed[in_pos]
        in_pos += 1
        row = bytearray(decompressed[in_pos : in_pos + stride])
        in_pos += stride
        if filt == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif filt == 2:
            for i in range(stride):
                row[i] = (row[i] + prev_row[i]) & 0xFF
        elif filt == 3:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev_row[i]
                row[i] = (row[i] + ((a + b) >> 1)) & 0xFF
        elif filt == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev_row[i]
                c = prev_row[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xFF
        prev_row = row
        dst_row = y * width * 4
        if bpp == 4:
            out[dst_row : dst_row + width * 4] = row
        else:
            for x in range(width):
                s = x * 3
                d = dst_row + x * 4
                out[d] = row[s]
                out[d + 1] = row[s + 1]
                out[d + 2] = row[s + 2]
                out[d + 3] = 255
    return width, height, out


def diff_png_region(a_path: Path, b_path: Path, max_x: int = 80) -> dict[str, Any]:
    """Compare pixels in the collapsed left rail (0..max_x) between two PNGs."""
    wa, ha, pa = decode_png_rgba(a_path.read_bytes())
    wb, hb, pb = decode_png_rgba(b_path.read_bytes())
    if (wa, ha) != (wb, hb):
        return {"same_dims": False, "a": [wa, ha], "b": [wb, hb], "diff_pct": 100.0}
    limit_x = min(wa, max_x)
    changed = 0
    total = limit_x * ha
    max_channel_delta = 0
    for y in range(ha):
        row_off = y * wa * 4
        for x in range(limit_x):
            i = row_off + x * 4
            dr = abs(pa[i] - pb[i])
            dg = abs(pa[i + 1] - pb[i + 1])
            db = abs(pa[i + 2] - pb[i + 2])
            mx = max(dr, dg, db)
            if mx > max_channel_delta:
                max_channel_delta = mx
            if mx > 2:
                changed += 1
    return {
        "same_dims": True,
        "region": [0, 0, limit_x, ha],
        "changed_pixels": changed,
        "total_pixels": total,
        "diff_pct": round((changed / total) * 100.0, 3) if total else 0.0,
        "max_channel_delta": max_channel_delta,
    }


def write_profile(profile_dir: Path, port: int, theme: str, features: list[str] | None, duration_ms: int = 200) -> None:
    dark_val = 1 if theme == "dark" else 0
    user_js = f"""
user_pref("marionette.port", {port});
user_pref("toolkit.legacyUserProfileCustomizations.stylesheets", true);
user_pref("sidebar.revamp", true);
user_pref("sidebar.verticalTabs", true);
user_pref("sidebar.visibility", "expand-on-hover");
user_pref("sidebar.animation.expand-on-hover.delay-duration-ms", 0);
user_pref("sidebar.animation.expand-on-hover.duration-ms", {duration_ms});
user_pref("ui.systemUsesDarkTheme", {dark_val});
user_pref("browser.theme.content-theme", {0 if theme == "dark" else 1});
user_pref("browser.theme.toolbar-theme", {0 if theme == "dark" else 1});
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.startup.homepage_override.mstone", "ignore");
user_pref("browser.tabs.warnOnClose", false);
user_pref("datareporting.policy.firstRunURL", "");
user_pref("browser.discovery.enabled", false);
user_pref("browser.newtabpage.activity-stream.feeds.section.topstories", false);
user_pref("browser.newtabpage.activity-stream.showSponsored", false);
user_pref("browser.newtabpage.activity-stream.showSponsoredTopSites", false);
user_pref("toolkit.telemetry.enabled", false);
"""
    (profile_dir / "user.js").write_text(user_js.strip() + "\n", encoding="utf-8")
    if features is not None:
        install_to_profile(profile_dir, features=features, source_dir=ROOT, write_prefs=False, backup=False)


def launch_firefox(profile_dir: Path, port: int, headless: bool = True) -> tuple[subprocess.Popen[bytes], MarionetteClient]:
    if not FIREFOX_BIN.exists():
        raise FileNotFoundError(f"Firefox not found at {FIREFOX_BIN}")
    env = os.environ.copy()
    env["MOZ_REMOTE_ALLOW_SYSTEM_ACCESS"] = "1"
    args = [str(FIREFOX_BIN)]
    if headless:
        args.append("--headless")
    args.extend(["--marionette", "--no-remote", "-profile", str(profile_dir)])
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)
    last_err: Exception | None = None
    for _ in range(80):
        if proc.poll() is not None:
            raise RuntimeError(f"Firefox exited early with code {proc.returncode}")
        try:
            client = MarionetteClient("127.0.0.1", port, timeout=15.0)
            return proc, client
        except Exception as e:
            last_err = e
            time.sleep(0.2)
    proc.terminate()
    raise RuntimeError(f"Timed out waiting for Marionette on port {port}: {last_err}")


DOM_PROBE_SCRIPT = r"""
const tabsRoot = document.getElementById("tabbrowser-tabs");
const pinnedContainer = document.getElementById("pinned-tabs-container");
const sc = document.getElementById("sidebar-container");
const tabbox = document.getElementById("tabbrowser-tabbox");
const splitter = document.getElementById("vertical-pinned-tabs-splitter");

const readTab = (el) => {
  const bg = el.querySelector(".tab-background");
  const icon = el.querySelector(".tab-icon-image");
  const label = el.querySelector(".tab-label-container");
  const content = el.querySelector(".tab-content");
  const tabCS = getComputedStyle(el);
  const bgCS = bg ? getComputedStyle(bg) : null;
  const iconCS = icon ? getComputedStyle(icon) : null;
  const labelCS = label ? getComputedStyle(label) : null;
  const contentCS = content ? getComputedStyle(content) : null;
  return {
    title: el.getAttribute("label") || "",
    pinned: el.hasAttribute("pinned"),
    selected: el.hasAttribute("selected"),
    hovered: el.matches(":hover"),
    rect: el.getBoundingClientRect().toJSON(),
    bgRect: bg ? bg.getBoundingClientRect().toJSON() : null,
    iconRect: icon ? icon.getBoundingClientRect().toJSON() : null,
    iconSrcLen: icon ? (icon.getAttribute("src") || "").length : 0,
    iconComputedW: iconCS ? parseFloat(iconCS.width) : 0,
    iconComputedH: iconCS ? parseFloat(iconCS.height) : 0,
    labelDisplay: labelCS ? labelCS.display : "",
    labelWidth: label ? label.getBoundingClientRect().width : 0,
    contentContain: contentCS ? contentCS.contain : "",
    bgColor: bgCS ? bgCS.backgroundColor : "",
    bgImage: bgCS ? bgCS.backgroundImage : "",
    bgBorderRadius: bgCS ? bgCS.borderRadius : "",
    bgBorderTopColor: bgCS ? bgCS.borderTopColor : "",
    bgBorderTopWidth: bgCS ? bgCS.borderTopWidth : "",
    bgBoxShadow: bgCS ? bgCS.boxShadow : "",
    display: tabCS.display,
  };
};

const pinnedTabs = pinnedContainer
  ? Array.from(pinnedContainer.querySelectorAll(".tabbrowser-tab")).map(readTab)
  : [];

const unpinnedTabs = Array.from(
  document.querySelectorAll("#tabbrowser-arrowscrollbox .tabbrowser-tab")
).map(readTab);

return {
  orient: tabsRoot ? tabsRoot.getAttribute("orient") : null,
  expanded: tabsRoot ? tabsRoot.hasAttribute("expanded") : false,
  scExpanded: sc ? sc.hasAttribute("sidebar-launcher-expanded") : false,
  rootExpandOnHover: document.documentElement.hasAttribute("sidebar-expand-on-hover"),
  prefersDark: window.matchMedia("(prefers-color-scheme: dark)").matches,
  sidebarRect: sc ? sc.getBoundingClientRect().toJSON() : null,
  tabboxRect: tabbox ? tabbox.getBoundingClientRect().toJSON() : null,
  pinnedContainerRect: pinnedContainer ? pinnedContainer.getBoundingClientRect().toJSON() : null,
  arrowscrollboxRect: (() => {
    const asb = document.getElementById("tabbrowser-arrowscrollbox");
    return asb ? asb.getBoundingClientRect().toJSON() : null;
  })(),
  splitterRect: splitter ? splitter.getBoundingClientRect().toJSON() : null,
  pinnedTabs,
  unpinnedTabs,
};
"""


def setup_tabs(client: MarionetteClient, theme: str) -> None:
    pinned_urls, unpinned_urls = build_sample_tabs(theme)
    client.set_context("chrome")
    client.exec_script(
        r"""
        const [pinnedUrls, unpinnedUrls] = arguments;
        const initialTabs = Array.from(gBrowser.tabs);
        const created = [];
        for (const u of pinnedUrls) {
          const t = gBrowser.addTrustedTab(u);
          gBrowser.pinTab(t);
          created.push(t);
        }
        for (const u of unpinnedUrls) {
          created.push(gBrowser.addTrustedTab(u));
        }
        gBrowser.selectedTab = created[1]; // Select Gmail (index 1) to showcase active Arc ring
        for (const old of initialTabs) {
          if (gBrowser.tabs.length > 1) {
            gBrowser.removeTab(old);
          }
        }
        return gBrowser.tabs.length;
        """,
        [pinned_urls, unpinned_urls],
    )
    # Wait for inline SVG favicons to finish attaching
    deadline = time.time() + 6.0
    while time.time() < deadline:
        ready = client.exec_script(
            r"""
            const imgs = Array.from(document.querySelectorAll("#pinned-tabs-container .tab-icon-image"));
            return imgs.length === 6 && imgs.every(img => (img.getAttribute("src") || "").length > 20);
            """
        )
        if ready:
            break
        time.sleep(0.15)
    time.sleep(0.35)


def wait_for_expand_state(client: MarionetteClient, target_expanded: bool, timeout: float = 2.5) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = client.exec_script(
            r"""
            const t = document.getElementById("tabbrowser-tabs");
            const sc = document.getElementById("sidebar-container");
            const anims = document.getAnimations({ subtree: true }).filter(a => a.playState === "running");
            return {
              expanded: t.hasAttribute("expanded"),
              scExpanded: sc.hasAttribute("sidebar-launcher-expanded"),
              activeVT: Boolean(SidebarController._activeViewTransition),
              runningAnims: anims.length
            };
            """
        )
        if state["expanded"] == target_expanded and state["scExpanded"] == target_expanded and not state["activeVT"]:
            break
        time.sleep(0.05)
    time.sleep(0.25)


def capture_mid_expand(client: MarionetteClient, out_dir: Path) -> tuple[str, list[str], list[dict[str, Any]]]:
    """Capture a mid-transition frame during hover-expand (attempt scrub, else timed capture)."""
    # Slow expand duration temporarily for deterministic mid-frame capture
    client.exec_script(
        r"""
        Services.prefs.setIntPref("sidebar.animation.expand-on-hover.duration-ms", 600);
        SidebarController._updateExpandOnHoverDuration();
        return true;
        """
    )
    client.move_pointer(25, 200, duration_ms=10)

    # Wait briefly for view transition to start, then inspect animations
    vt_info: dict[str, Any] = {"started": False, "animCount": 0, "scrubbed": False, "vtDetails": []}
    deadline = time.time() + 0.6
    while time.time() < deadline:
        vt_info = client.exec_script(
            r"""
            const vt = SidebarController._activeViewTransition;
            const anims = document.getAnimations({ subtree: true });
            const vtAnims = anims.filter(a => {
              const pe = a.effect && a.effect.pseudoElement;
              return pe && pe.includes("view-transition");
            });
            return {
              started: Boolean(vt),
              animCount: anims.length,
              vtAnimCount: vtAnims.length,
              vtPseudos: vtAnims.map(a => a.effect.pseudoElement),
              vtDetails: vtAnims.map(a => ({
                pseudo: a.effect.pseudoElement,
                kf: (a.effect.getKeyframes ? a.effect.getKeyframes() : []).map(k => ({
                  offset: k.offset,
                  borderTopLeftRadius: k.borderTopLeftRadius ?? null,
                  opacity: k.opacity ?? null,
                  width: k.width ?? null,
                  height: k.height ?? null,
                })),
              })),
            };
            """
        )
        if vt_info.get("vtAnimCount", 0) > 0:
            break
        time.sleep(0.01)

    method = "timed-capture"
    if vt_info.get("vtAnimCount", 0) > 0:
        # Pause & scrub all active View Transition animations to 50%
        client.exec_script(
            r"""
            const anims = document.getAnimations({ subtree: true }).filter(a => {
              const pe = a.effect && a.effect.pseudoElement;
              return pe && pe.includes("view-transition");
            });
            window.__vfScrubAnims = anims;
            for (const a of anims) {
              a.pause();
              const dur = a.effect.getComputedTiming().duration || 600;
              a.currentTime = Number(dur) * 0.5;
            }
            return anims.length;
            """
        )
        time.sleep(0.05)
        (out_dir / "02_mid_expand_50.png").write_bytes(client.screenshot_png())

        # Also capture 25% and 75% to inspect cross-fade curve
        for pct, fname in [(0.25, "02_mid_expand_25.png"), (0.75, "02_mid_expand_75.png")]:
            client.exec_script(
                r"""
                const pct = arguments[0];
                for (const a of (window.__vfScrubAnims || [])) {
                  const dur = a.effect.getComputedTiming().duration || 600;
                  a.currentTime = Number(dur) * pct;
                }
                return true;
                """,
                [pct],
            )
            time.sleep(0.04)
            (out_dir / fname).write_bytes(client.screenshot_png())

        # Resume and let transition finish cleanly
        client.exec_script(
            r"""
            for (const a of (window.__vfScrubAnims || [])) {
              try { a.play(); } catch (e) {}
            }
            delete window.__vfScrubAnims;
            return true;
            """
        )
        method = f"paused-scrub ({vt_info.get('vtAnimCount')} VT anims: {vt_info.get('vtPseudos')})"
    else:
        # Fallback: timed mid-flight capture around 50% of 600ms
        time.sleep(0.24)
        (out_dir / "02_mid_expand_50.png").write_bytes(client.screenshot_png())
        method = f"timed-capture (vt_info={vt_info})"

    wait_for_expand_state(client, True, timeout=3.0)
    # Restore normal duration
    client.exec_script(
        r"""
        Services.prefs.setIntPref("sidebar.animation.expand-on-hover.duration-ms", 200);
        SidebarController._updateExpandOnHoverDuration();
        return true;
        """
    )
    return method, list(vt_info.get("vtPseudos", [])), list(vt_info.get("vtDetails", []))


def run_variant(variant_name: str, theme: str, features: list[str] | None) -> dict[str, Any]:
    out_dir = OUTPUT_DIR / f"{variant_name}_{theme}"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    profile_dir = Path(tempfile.mkdtemp(prefix=f"ff_harness_{variant_name}_{theme}_"))
    port = find_free_port()
    proc: subprocess.Popen[bytes] | None = None
    client: MarionetteClient | None = None

    try:
        write_profile(profile_dir, port, theme=theme, features=features, duration_ms=200)
        proc, client = launch_firefox(profile_dir, port, headless=True)
        client.new_session()
        client.set_window_rect(1280, 820)
        setup_tabs(client, theme)

        # Ensure pointer is away from sidebar for collapsed state
        client.move_pointer(600, 300, duration_ms=10)
        wait_for_expand_state(client, False)
        collapsed = client.exec_script(DOM_PROBE_SCRIPT)
        (out_dir / "01_collapsed.png").write_bytes(client.screenshot_png())

        # Hover-expand with mid-transition capture
        mid_method, vt_pseudos, vt_details = capture_mid_expand(client, out_dir)
        expanded = client.exec_script(DOM_PROBE_SCRIPT)
        (out_dir / "03_expanded.png").write_bytes(client.screenshot_png())

        # Hover the first unselected pinned tile (index 0: GitHub) while staying expanded
        tile0 = expanded["pinnedTabs"][0]["rect"]
        cx = tile0["x"] + tile0["width"] / 2.0
        cy = tile0["y"] + tile0["height"] / 2.0
        client.move_pointer(cx, cy, duration_ms=30)
        time.sleep(0.28)
        expanded_hover = client.exec_script(DOM_PROBE_SCRIPT)
        (out_dir / "04_expanded_tile_hover.png").write_bytes(client.screenshot_png())

        # Collapse back
        client.move_pointer(600, 300, duration_ms=30)
        wait_for_expand_state(client, False)
        collapsed_after = client.exec_script(DOM_PROBE_SCRIPT)
        (out_dir / "05_collapsed_after.png").write_bytes(client.screenshot_png())

        # Single pinned tab test: keep only the selected pinned tab (Gmail), expand, and probe
        client.exec_script(
            r"""
            const pinned = Array.from(
              document.querySelectorAll("#pinned-tabs-container .tabbrowser-tab")
            );
            const keep = pinned.find(el => el.hasAttribute("selected")) || pinned[0];
            for (const el of pinned) {
              if (el !== keep) gBrowser.unpinTab(el);
            }
            return gBrowser.pinnedTabCount;
            """
        )
        time.sleep(0.15)
        client.move_pointer(25, 200, duration_ms=20)
        wait_for_expand_state(client, True)
        expanded_single_pinned = client.exec_script(DOM_PROBE_SCRIPT)
        (out_dir / "07_expanded_single_pinned.png").write_bytes(client.screenshot_png())
        client.move_pointer(600, 300, duration_ms=20)
        wait_for_expand_state(client, False)

        # Capture about:newtab in content context to verify userContent.css harness path
        client.exec_script(
            r"""
            window.__vfNewTab = gBrowser.addTrustedTab("about:newtab");
            gBrowser.selectedTab = window.__vfNewTab;
            return true;
            """
        )
        time.sleep(0.7)
        client.set_context("content")
        handles = client.cmd("WebDriver:GetWindowHandles", {})
        if handles:
            client.cmd("WebDriver:SwitchToWindow", {"handle": handles[-1]})
        newtab_title = client.exec_script("return document.title;")
        (out_dir / "06_newtab_content.png").write_bytes(client.screenshot_png())
        client.set_context("chrome")
        client.exec_script(
            r"""
            if (window.__vfNewTab) {
              gBrowser.removeTab(window.__vfNewTab);
              delete window.__vfNewTab;
            }
            return true;
            """
        )

        metrics = {
            "variant": variant_name,
            "theme": theme,
            "features": features,
            "mid_transition_method": mid_method,
            "vt_pseudos": vt_pseudos,
            "vt_details": vt_details,
            "newtab_title": newtab_title,
            "out_dir": str(out_dir),
            "collapsed": collapsed,
            "expanded": expanded,
            "expanded_hover": expanded_hover,
            "collapsed_after": collapsed_after,
            "expanded_single_pinned": expanded_single_pinned,
        }
        (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
        return metrics
    finally:
        if client is not None:
            client.close()
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        shutil.rmtree(profile_dir, ignore_errors=True)


def cluster_coords(values: list[float], tol: float = 2.0) -> list[float]:
    clusters: list[float] = []
    for v in sorted(values):
        if not clusters or abs(v - clusters[-1]) > tol:
            clusters.append(v)
    return clusters


def check_invariants(custom: dict[str, Any], baseline: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    col = custom["collapsed"]
    exp = custom["expanded"]
    hov = custom["expanded_hover"]
    col_after = custom["collapsed_after"]
    pinned = exp["pinnedTabs"]
    unpinned = exp["unpinnedTabs"]

    # 1. Collapsed untouched vs baseline
    if baseline is not None:
        bcol = baseline["collapsed"]
        sw_delta = abs(col["sidebarRect"]["width"] - bcol["sidebarRect"]["width"])
        max_rect_delta = 0.0
        max_icon_delta = 0.0
        for ct, bt in zip(col["pinnedTabs"], bcol["pinnedTabs"]):
            for k in ("x", "y", "width", "height"):
                max_rect_delta = max(max_rect_delta, abs(ct["rect"][k] - bt["rect"][k]))
            max_icon_delta = max(
                max_icon_delta,
                abs(ct["iconComputedW"] - bt["iconComputedW"]),
                abs(ct["iconComputedH"] - bt["iconComputedH"]),
            )
        # Pixel diff in left collapsed rail
        b_png = Path(baseline["out_dir"]) / "01_collapsed.png"
        c_png = Path(custom["out_dir"]) / "01_collapsed.png"
        px_diff = diff_png_region(b_png, c_png, max_x=int(bcol["sidebarRect"]["width"]) + 10)
        ok = sw_delta <= 1.5 and max_rect_delta <= 1.5 and max_icon_delta <= 1.0 and px_diff["diff_pct"] <= 0.5
        add(
            "collapsed_matches_baseline",
            ok,
            f"sidebar_w_delta={sw_delta:.2f}px rect_delta={max_rect_delta:.2f}px icon_delta={max_icon_delta:.2f}px rail_px_diff={px_diff['diff_pct']}%",
        )

    # 2. Zero content reflow
    dx = abs(exp["tabboxRect"]["left"] - col["tabboxRect"]["left"])
    dw = abs(exp["tabboxRect"]["width"] - col["tabboxRect"]["width"])
    add(
        "zero_content_reflow",
        dx <= 1.0 and dw <= 1.0,
        f"left_delta={dx:.2f}px width_delta={dw:.2f}px (collapsed={col['tabboxRect']['left']:.1f}/{col['tabboxRect']['width']:.1f}, expanded={exp['tabboxRect']['left']:.1f}/{exp['tabboxRect']['width']:.1f})",
    )

    # 3. Expanded state attributes active
    add(
        "expanded_state_active",
        exp["expanded"] and exp["scExpanded"],
        f"expanded={exp['expanded']} sidebar-launcher-expanded={exp['scExpanded']} sidebar_w={exp['sidebarRect']['width']:.1f}px",
    )

    # 4. 2x3 Arc tile grid
    xs = [t["rect"]["x"] + t["rect"]["width"] / 2.0 for t in pinned]
    ys = [t["rect"]["y"] + t["rect"]["height"] / 2.0 for t in pinned]
    x_cols = cluster_coords(xs, tol=3.0)
    y_rows = cluster_coords(ys, tol=3.0)
    add(
        "expanded_grid_2x3",
        len(pinned) == 6 and len(x_cols) == 2 and len(y_rows) == 3,
        f"count={len(pinned)} cols={len(x_cols)} ({[round(c,1) for c in x_cols]}) rows={len(y_rows)} ({[round(r,1) for r in y_rows]})",
    )

    # 5. Tile dimensions consistent & button-sized
    widths = [t["rect"]["width"] for t in pinned]
    heights = [t["rect"]["height"] for t in pinned]
    w_ok = min(widths) >= 85.0 and (max(widths) - min(widths)) <= 2.0
    h_ok = 46.0 <= min(heights) and max(heights) <= 60.0 and (max(heights) - min(heights)) <= 2.0
    add(
        "expanded_tile_dimensions",
        w_ok and h_ok,
        f"w=[{min(widths):.1f}..{max(widths):.1f}] h=[{min(heights):.1f}..{max(heights):.1f}]",
    )

    # 6. No pairwise overlap, no right clipping, above unpinned strip
    overlaps = 0
    for i in range(len(pinned)):
        a = pinned[i]["rect"]
        for j in range(i + 1, len(pinned)):
            b = pinned[j]["rect"]
            ox = min(a["right"], b["right"]) - max(a["left"], b["left"])
            oy = min(a["bottom"], b["bottom"]) - max(a["top"], b["top"])
            if ox > 0.5 and oy > 0.5:
                overlaps += 1
    sb_right = exp["sidebarRect"]["right"]
    max_right = max(t["rect"]["right"] for t in pinned)
    max_bottom = max(t["rect"]["bottom"] for t in pinned)
    first_unpinned_top = min(t["rect"]["top"] for t in unpinned) if unpinned else max_bottom + 10
    add(
        "expanded_no_overlap_no_clip",
        overlaps == 0 and max_right <= sb_right + 0.5 and max_bottom <= first_unpinned_top + 0.5,
        f"overlaps={overlaps} max_right={max_right:.1f}/{sb_right:.1f} max_bottom={max_bottom:.1f} <= unpinned_top={first_unpinned_top:.1f}",
    )

    # 7. Enlarged centered icons
    min_icon = min(min(t["iconComputedW"], t["iconComputedH"]) for t in pinned)
    max_off_x = 0.0
    max_off_y = 0.0
    for t in pinned:
        br = t["bgRect"]
        ir = t["iconRect"]
        max_off_x = max(max_off_x, abs((ir["x"] + ir["width"] / 2.0) - (br["x"] + br["width"] / 2.0)))
        max_off_y = max(max_off_y, abs((ir["y"] + ir["height"] / 2.0) - (br["y"] + br["height"] / 2.0)))
    add(
        "expanded_icons_large_centered",
        min_icon >= 20.0 and max_off_x <= 2.0 and max_off_y <= 2.0,
        f"min_icon={min_icon:.1f}px center_offset=({max_off_x:.2f}px, {max_off_y:.2f}px)",
    )

    # 8. Labels hidden
    hidden_ok = all(t["labelDisplay"] == "none" or t["labelWidth"] <= 0.5 for t in pinned)
    add(
        "expanded_labels_hidden",
        hidden_ok,
        f"displays={sorted(set(t['labelDisplay'] for t in pinned))} max_w={max(t['labelWidth'] for t in pinned):.1f}px",
    )

    # 9. Selected & hovered differentiation
    sel = next((t for t in pinned if t["selected"]), None)
    unsel = next((t for t in pinned if not t["selected"]), None)
    hov_tile = hov["pinnedTabs"][0]
    hov_ref = hov["pinnedTabs"][2]
    sel_diff = sel is not None and unsel is not None and (
        sel["bgImage"] != unsel["bgImage"] or sel["bgColor"] != unsel["bgColor"]
    )
    hov_diff = hov_tile["hovered"] and (
        hov_tile["bgColor"] != hov_ref["bgColor"] or hov_tile["bgImage"] != hov_ref["bgImage"]
    )
    add(
        "active_and_hover_differentiated",
        sel_diff and hov_diff,
        f"sel_diff={sel_diff} hov_matched={hov_tile['hovered']} hov_diff={hov_diff} sel_bg_img={sel['bgImage'][:48] if sel else None}",
    )

    # 10. Collapsed restored after leave
    restore_sw = abs(col_after["sidebarRect"]["width"] - col["sidebarRect"]["width"])
    restore_h = max(abs(a["rect"]["height"] - b["rect"]["height"]) for a, b in zip(col_after["pinnedTabs"], col["pinnedTabs"]))
    add(
        "collapsed_after_restored",
        not col_after["expanded"] and restore_sw <= 1.5 and restore_h <= 1.5,
        f"expanded={col_after['expanded']} sw_delta={restore_sw:.2f}px h_delta={restore_h:.2f}px",
    )

    # 11. Unpinned vertical tab list unaffected (single column with visible labels)
    unp_xs = cluster_coords([t["rect"]["x"] for t in unpinned], tol=2.0)
    unp_labels_ok = all(t["labelDisplay"] != "none" and t["labelWidth"] > 20.0 for t in unpinned)
    add(
        "unpinned_list_untouched",
        len(unpinned) == 4 and len(unp_xs) == 1 and unp_labels_ok,
        f"count={len(unpinned)} cols={len(unp_xs)} min_label_w={min(t['labelWidth'] for t in unpinned):.1f}px",
    )

    # 12. Continuous geometric View Transition + shape/splitter/title dissolve (no sidebar/icon fade)
    vt_pseudos = custom.get("vt_pseudos", [])
    vt_details = custom.get("vt_details", [])
    groups = [p for p in vt_pseudos if p.startswith("::view-transition-group(")]
    has_group = "::view-transition-group(sidebar-launcher)" in groups
    has_morph_parts = (
        "::view-transition-group(vf-splitter)" in groups
        and "::view-transition-group(vf-unpinned)" in groups
        and len(groups) >= 15
    )
    radius_pairs = [
        d for d in vt_details
        if d["pseudo"].startswith("::view-transition-image-pair(")
        and any(k.get("borderTopLeftRadius") for k in d.get("kf", []))
    ]
    has_radius_morph = len(radius_pairs) >= 6
    has_splitter_dissolve = (
        "::view-transition-old(vf-splitter)" in vt_pseudos
        and "::view-transition-new(vf-splitter)" in vt_pseudos
    )
    has_unpinned_dissolve = (
        "::view-transition-old(vf-unpinned)" in vt_pseudos
        and "::view-transition-new(vf-unpinned)" in vt_pseudos
    )
    sidebar_no_fade = (
        "::view-transition-old(sidebar-launcher)" not in vt_pseudos
        and "::view-transition-new(sidebar-launcher)" not in vt_pseudos
    )
    # Count old/new on -ua-view-transition-name-* : only the 6 .vf-pin-bg cards should dissolve (12),
    # while the 6 .vf-pin-icon icons must NOT fade (0)
    ua_fades = [
        p for p in vt_pseudos
        if (p.startswith("::view-transition-old(-ua-") or p.startswith("::view-transition-new(-ua-"))
    ]
    icons_no_fade = len(ua_fades) == 12
    add(
        "native_slide_transition_morph",
        has_group and has_morph_parts and has_radius_morph and has_splitter_dissolve and has_unpinned_dissolve and sidebar_no_fade and icons_no_fade,
        f"groups={len(groups)} radius_pairs={len(radius_pairs)} splitter_dissolve={has_splitter_dissolve} unpinned_dissolve={has_unpinned_dissolve} sidebar_no_fade={sidebar_no_fade} card_fades_only={len(ua_fades)}/12",
    )

    # 13. Unpinned icons maintain identical relative (x, y) inside #tabbrowser-arrowscrollbox
    col_asb = col.get("arrowscrollboxRect")
    exp_asb = exp.get("arrowscrollboxRect")
    max_rel_delta = 0.0
    if col_asb and exp_asb and len(col["unpinnedTabs"]) == len(exp["unpinnedTabs"]):
        for ct, et in zip(col["unpinnedTabs"], exp["unpinnedTabs"]):
            cx = ct["iconRect"]["x"] - col_asb["x"]
            cy = ct["iconRect"]["y"] - col_asb["y"]
            ex = et["iconRect"]["x"] - exp_asb["x"]
            ey = et["iconRect"]["y"] - exp_asb["y"]
            max_rel_delta = max(max_rel_delta, abs(cx - ex), abs(cy - ey))
        rel_ok = max_rel_delta <= 0.5
    else:
        rel_ok = False
    add(
        "unpinned_icons_aligned_relative",
        rel_ok,
        f"max_rel_delta={max_rel_delta:.2f}px",
    )

    # 13. Single pinned tab spans full row width with centered enlarged icon
    sp = custom.get("expanded_single_pinned", {})
    sp_tabs = sp.get("pinnedTabs", [])
    if len(sp_tabs) == 1:
        t = sp_tabs[0]
        r = t["rect"]
        br = t["bgRect"]
        ir = t["iconRect"]
        expected_w = sp["sidebarRect"]["width"] - 21.0
        w_ok = abs(r["width"] - expected_w) <= 3.0 and r["width"] >= 205.0
        h_ok = 46.0 <= r["height"] <= 60.0
        off_x = abs((ir["x"] + ir["width"] / 2.0) - (br["x"] + br["width"] / 2.0))
        off_y = abs((ir["y"] + ir["height"] / 2.0) - (br["y"] + br["height"] / 2.0))
        icon_ok = min(t["iconComputedW"], t["iconComputedH"]) >= 20.0 and off_x <= 2.0 and off_y <= 2.0
        add(
            "single_pinned_full_row",
            w_ok and h_ok and icon_ok,
            f"w={r['width']:.1f}px (expected~{expected_w:.1f}px) h={r['height']:.1f}px icon={t['iconComputedW']:.1f}px center_offset=({off_x:.2f}px, {off_y:.2f}px)",
        )
    else:
        add("single_pinned_full_row", False, f"expected 1 pinned tab, got {len(sp_tabs)}")

    return checks


def generate_html_report(runs: list[dict[str, Any]], all_checks: dict[str, list[dict[str, Any]]]) -> Path:
    stages = [
        ("01_collapsed.png", "Collapsed"),
        ("02_mid_expand_25.png", "Expand 25%"),
        ("02_mid_expand_50.png", "Expand 50%"),
        ("02_mid_expand_75.png", "Expand 75%"),
        ("03_expanded.png", "Expanded"),
        ("04_expanded_tile_hover.png", "Tile Hover"),
        ("05_collapsed_after.png", "Collapsed After"),
        ("07_expanded_single_pinned.png", "Single Pinned"),
        ("06_newtab_content.png", "New Tab"),
    ]
    sections = []
    for run in runs:
        key = f"{run['variant']}_{run['theme']}"
        out_dir = Path(run["out_dir"])
        cards = []
        for fname, label in stages:
            fpath = out_dir / fname
            if fpath.exists():
                rel = f"{key}/{fname}"
                cards.append(
                    f'<figure><a href="{rel}" target="_blank">'
                    f'<img src="{rel}" alt="{html.escape(label)}"></a>'
                    f'<figcaption>{html.escape(label)}</figcaption></figure>'
                )
        checks_html = ""
        if key in all_checks:
            rows = []
            for c in all_checks[key]:
                badge = "PASS" if c["ok"] else "FAIL"
                cls = "pass" if c["ok"] else "fail"
                rows.append(
                    f'<tr class="{cls}"><td class="badge">{badge}</td>'
                    f'<td><code>{html.escape(c["name"])}</code></td>'
                    f'<td>{html.escape(c["detail"])}</td></tr>'
                )
            checks_html = f'<table class="checks">{"".join(rows)}</table>'

        sections.append(
            f'<section><h2>{html.escape(key)}</h2>'
            f'<p class="meta">Mid-transition capture: <code>{html.escape(run["mid_transition_method"])}</code></p>'
            f'<div class="strip">{"".join(cards)}</div>{checks_html}</section>'
        )

    doc = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>VerticalFox Visual Harness Report</title>
<style>
  body {{ font: 14px/1.5 -apple-system, BlinkMacSystemFont, system-ui, sans-serif; margin: 24px; background: #0f111a; color: #e2e8f0; }}
  h1 {{ margin: 0 0 8px; font-size: 22px; }}
  h2 {{ margin: 28px 0 6px; font-size: 16px; color: #93c5fd; }}
  .meta {{ margin: 0 0 12px; color: #94a3b8; font-size: 12px; }}
  .strip {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 12px; }}
  figure {{ margin: 0; background: #1a1d2e; border: 1px solid #2b3048; border-radius: 10px; overflow: hidden; }}
  figure img {{ width: 100%; display: block; }}
  figcaption {{ padding: 6px 10px; font-size: 12px; color: #cbd5e1; }}
  table.checks {{ width: 100%; border-collapse: collapse; margin-top: 12px; font-size: 12px; background: #141726; border-radius: 8px; overflow: hidden; }}
  table.checks td {{ padding: 6px 10px; border-bottom: 1px solid #23273d; vertical-align: top; }}
  table.checks tr.pass td.badge {{ color: #4ade80; font-weight: 700; width: 52px; }}
  table.checks tr.fail td.badge {{ color: #f87171; font-weight: 700; width: 52px; }}
</style></head>
<body>
  <h1>VerticalFox — Firefox 162+ Visual & Invariant Report</h1>
  <p class="meta">Generated {time.strftime('%Y-%m-%d %H:%M:%S')} · Baseline vs Custom Arc-style expanded pinned tabs</p>
  {"".join(sections)}
</body></html>"""
    report_path = OUTPUT_DIR / "report.html"
    report_path.write_text(doc, encoding="utf-8")
    return report_path


def check_motion_only_invariants(custom: dict[str, Any], baseline: dict[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    col = custom["collapsed"]
    exp = custom["expanded"]
    col_after = custom["collapsed_after"]
    bcol = baseline["collapsed"]
    pinned = exp["pinnedTabs"]
    unpinned = exp["unpinnedTabs"]

    # 1. Collapsed matches baseline
    sw_delta = abs(col["sidebarRect"]["width"] - bcol["sidebarRect"]["width"])
    max_rect_delta = max(
        abs(ct["rect"][k] - bt["rect"][k])
        for ct, bt in zip(col["pinnedTabs"], bcol["pinnedTabs"])
        for k in ("x", "y", "width", "height")
    )
    b_png = Path(baseline["out_dir"]) / "01_collapsed.png"
    c_png = Path(custom["out_dir"]) / "01_collapsed.png"
    px_diff = diff_png_region(b_png, c_png, max_x=int(bcol["sidebarRect"]["width"]) + 10)
    add(
        "collapsed_matches_baseline",
        sw_delta <= 1.5 and max_rect_delta <= 1.5 and px_diff["diff_pct"] <= 0.5,
        f"sidebar_w_delta={sw_delta:.2f}px rect_delta={max_rect_delta:.2f}px rail_px_diff={px_diff['diff_pct']}%",
    )

    # 2. Zero content reflow
    dx = abs(exp["tabboxRect"]["left"] - col["tabboxRect"]["left"])
    dw = abs(exp["tabboxRect"]["width"] - col["tabboxRect"]["width"])
    add(
        "zero_content_reflow",
        dx <= 1.0 and dw <= 1.0,
        f"left_delta={dx:.2f}px width_delta={dw:.2f}px",
    )

    # 3. Stock pinned tabs preserved (1-col, 24px radius, visible labels, 16px icons)
    pin_xs = cluster_coords([t["rect"]["x"] for t in pinned], tol=2.0)
    rads = sorted(set(t["bgBorderRadius"] for t in pinned))
    min_lbl = min(t["labelWidth"] for t in pinned)
    max_icon = max(t["iconComputedW"] for t in pinned)
    add(
        "stock_pinned_preserved",
        len(pinned) == 6 and len(pin_xs) == 1 and rads == ["24px"] and min_lbl >= 20.0 and max_icon <= 17.0,
        f"count={len(pinned)} cols={len(pin_xs)} radius={rads} min_label_w={min_lbl:.1f}px max_icon={max_icon:.1f}px",
    )

    # 4. Stock-safe motion dissolves (vf-pinned, vf-splitter, vf-unpinned; no Arc radius pairs; no sidebar fade)
    vt_pseudos = custom.get("vt_pseudos", [])
    vt_details = custom.get("vt_details", [])
    has_groups = all(
        f"::view-transition-group({n})" in vt_pseudos
        for n in ("sidebar-launcher", "vf-pinned", "vf-splitter", "vf-unpinned")
    )
    has_dissolves = all(
        f"::view-transition-old({n})" in vt_pseudos and f"::view-transition-new({n})" in vt_pseudos
        for n in ("vf-pinned", "vf-splitter", "vf-unpinned")
    )
    sidebar_no_fade = (
        "::view-transition-old(sidebar-launcher)" not in vt_pseudos
        and "::view-transition-new(sidebar-launcher)" not in vt_pseudos
    )
    radius_pairs = [
        d for d in vt_details
        if d["pseudo"].startswith("::view-transition-image-pair(")
        and any(k.get("borderTopLeftRadius") for k in d.get("kf", []))
    ]
    ua_cards = [p for p in vt_pseudos if "-ua-" in p]
    add(
        "stock_motion_dissolves",
        has_groups and has_dissolves and sidebar_no_fade and len(radius_pairs) == 0 and len(ua_cards) == 0,
        f"groups={has_groups} dissolves={has_dissolves} sidebar_no_fade={sidebar_no_fade} radius_pairs={len(radius_pairs)} ua_cards={len(ua_cards)}",
    )

    # 5. Relative icon alignment for both pinned and unpinned tabs (guarantees zero jump with block-size: auto)
    col_pin_box = col.get("pinnedContainerRect")
    exp_pin_box = exp.get("pinnedContainerRect")
    max_pin_rel = max(
        max(
            abs((ct["iconRect"]["x"] - col_pin_box["x"]) - (et["iconRect"]["x"] - exp_pin_box["x"])),
            abs((ct["iconRect"]["y"] - col_pin_box["y"]) - (et["iconRect"]["y"] - exp_pin_box["y"])),
        )
        for ct, et in zip(col["pinnedTabs"], exp["pinnedTabs"])
    )
    col_asb = col.get("arrowscrollboxRect")
    exp_asb = exp.get("arrowscrollboxRect")
    max_unp_rel = max(
        max(
            abs((ct["iconRect"]["x"] - col_asb["x"]) - (et["iconRect"]["x"] - exp_asb["x"])),
            abs((ct["iconRect"]["y"] - col_asb["y"]) - (et["iconRect"]["y"] - exp_asb["y"])),
        )
        for ct, et in zip(col["unpinnedTabs"], exp["unpinnedTabs"])
    )
    add(
        "pinned_icons_aligned_relative",
        max_pin_rel <= 0.5,
        f"max_rel_delta={max_pin_rel:.2f}px",
    )
    add(
        "unpinned_icons_aligned_relative",
        max_unp_rel <= 0.5,
        f"max_rel_delta={max_unp_rel:.2f}px",
    )

    # 6. Unpinned list untouched
    unp_xs = cluster_coords([t["rect"]["x"] for t in unpinned], tol=2.0)
    unp_labels_ok = all(t["labelDisplay"] != "none" and t["labelWidth"] > 20.0 for t in unpinned)
    add(
        "unpinned_list_untouched",
        len(unpinned) == 4 and len(unp_xs) == 1 and unp_labels_ok,
        f"count={len(unpinned)} cols={len(unp_xs)} min_label_w={min(t['labelWidth'] for t in unpinned):.1f}px",
    )

    # 7. Collapsed restored after leave
    restore_sw = abs(col_after["sidebarRect"]["width"] - col["sidebarRect"]["width"])
    add(
        "collapsed_after_restored",
        not col_after["expanded"] and restore_sw <= 1.5,
        f"expanded={col_after['expanded']} sw_delta={restore_sw:.2f}px",
    )
    return checks


def run_interactive(theme: str, features: list[str]) -> int:
    profile_dir = Path(tempfile.mkdtemp(prefix=f"ff_harness_interactive_{theme}_"))
    port = find_free_port()
    proc: subprocess.Popen[bytes] | None = None
    client: MarionetteClient | None = None
    try:
        write_profile(profile_dir, port, theme=theme, features=features, duration_ms=200)
        proc, client = launch_firefox(profile_dir, port, headless=False)
        client.new_session()
        client.set_window_rect(1280, 820)
        setup_tabs(client, theme)
        client.close()
        client = None
        print(f"Interactive VerticalFox ({theme}, features={','.join(features)}) preview launched with isolated profile.")
        print("Hover the left sidebar to test transitions. Close the window or press Ctrl+C to exit.")
        proc.wait()
        return 0
    except KeyboardInterrupt:
        print("\nClosing interactive preview...")
        return 0
    finally:
        if client is not None:
            client.close()
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        shutil.rmtree(profile_dir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="VerticalFox Firefox 162+ CSS test harness")
    parser.add_argument("--interactive", action="store_true", help="Launch headed interactive preview window")
    parser.add_argument("--light", action="store_true", help="Use light theme for --interactive")
    parser.add_argument("--dark", action="store_true", help="Use dark theme for --interactive (default)")
    parser.add_argument(
        "--features",
        default="sidebar-motion,arc-pinned-tabs",
        help="Comma-separated features for --interactive (default: sidebar-motion,arc-pinned-tabs)",
    )
    args = parser.parse_args()

    if args.interactive:
        theme = "light" if args.light else "dark"
        feats = [tok.strip() for tok in args.features.split(",") if tok.strip()]
        return run_interactive(theme, feats)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    print("Running baseline (dark)...")
    baseline_dark = run_variant("baseline", "dark", features=None)
    print("Running motion_only (dark)...")
    motion_only_dark = run_variant("motion_only", "dark", features=["sidebar-motion"])
    print("Running full (dark)...")
    full_dark = run_variant("full", "dark", features=["sidebar-motion", "arc-pinned-tabs"])
    print("Running full (light)...")
    full_light = run_variant("full", "light", features=["sidebar-motion", "arc-pinned-tabs"])

    runs = [baseline_dark, motion_only_dark, full_dark, full_light]
    all_checks = {
        "motion_only_dark": check_motion_only_invariants(motion_only_dark, baseline=baseline_dark),
        "full_dark": check_invariants(full_dark, baseline=baseline_dark),
        "full_light": check_invariants(full_light, baseline=None),
    }

    report_path = generate_html_report(runs, all_checks)
    summary_path = OUTPUT_DIR / "results.json"
    summary_path.write_text(json.dumps({"checks": all_checks}, indent=2), encoding="utf-8")

    failed = 0
    for key, checks in all_checks.items():
        print(f"\n=== {key} ===")
        for c in checks:
            status = "PASS" if c["ok"] else "FAIL"
            if not c["ok"]:
                failed += 1
            print(f"  [{status}] {c['name']}: {c['detail']}")

    print(f"\nReport: {report_path}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
