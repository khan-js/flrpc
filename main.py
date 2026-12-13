"""
flrpc - FL Studio Discord Rich Presence (Windows system tray app).

Shows your FL Studio activity on your Discord profile, runs quietly in the
system tray, logs problems to fl_rpc_error.log, and reconnects automatically
when Discord or FL Studio is closed and reopened.

Community / support: https://discord.gg/ycZNxqDXve
"""
from __future__ import annotations

import asyncio
import copy
import ctypes
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Optional

APP_NAME = "flrpc"
DEFAULT_INVITE = "https://discord.gg/ycZNxqDXve"
# Replace with your Discord Application ID. Client IDs are public, not secret.
DEFAULT_CLIENT_ID = "YOUR_APPLICATION_ID"
UNTITLED = "Untitled Project"
SECRET = "Secret Project"
FL_PROCESSES = {"fl64.exe", "fl.exe"}
TITLE_RE = re.compile(r"^(?P<name>.+?)\s+-\s+FL Studio\b.*$", re.IGNORECASE)


def _data_dir() -> Path:
    base = Path(os.environ.get("APPDATA", str(Path.home()))) / "flrpc"
    base.mkdir(parents=True, exist_ok=True)
    return base


CONFIG_PATH = _data_dir() / "config.json"
LOG_PATH = _data_dir() / "fl_rpc_error.log"

DEFAULT_CONFIG: dict[str, Any] = {
    "client_id": "",
    "details_format": "Working on {project}",
    "status_text": {"playing": "Cooking (Playing)", "cooking": "Cooking", "idle": "Idling"},
    "large_image_key": "fl_studio",
    "large_image_text": "FL Studio",
    "small_image_keys": {"playing": "playing", "cooking": "cooking", "idle": "idle"},
    "show_discord_button": True,
    "discord_button_label": "Join Discord Community",
    "discord_invite_url": DEFAULT_INVITE,
    "hide_project_name": False,
    "hide_bpm": False,
    "audio_detection": True,
    "update_interval_seconds": 15,
    "project_folders": [],
    "log_level": "INFO",
}

# --------------------------------------------------------------------------- #
# Logging
# --------------------------------------------------------------------------- #
log = logging.getLogger("fl_rpc")
log.setLevel(logging.INFO)
try:
    _handler: logging.Handler = RotatingFileHandler(
        LOG_PATH, maxBytes=512_000, backupCount=2, encoding="utf-8")
except OSError:
    _handler = logging.StreamHandler()
_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
log.addHandler(_handler)

_logged_once: set[str] = set()


def log_once(key: str, level: int, msg: str, *args: Any) -> None:
    """Log a message only the first time `key` is seen (avoids log spam)."""
    if key not in _logged_once:
        _logged_once.add(key)
        log.log(level, msg, *args)


def _excepthook(exc_type, exc, tb):
    log.critical("Unhandled exception", exc_info=(exc_type, exc, tb))


def _thread_excepthook(args):
    log.critical("Unhandled exception in thread %s", getattr(args.thread, "name", "?"),
                 exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


sys.excepthook = _excepthook
threading.excepthook = _thread_excepthook


def message_box(text: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(0, text, APP_NAME, 0x10)
    except Exception:
        print(text, file=sys.stderr)


# --------------------------------------------------------------------------- #
# Third-party imports (fail loudly but gracefully)
# --------------------------------------------------------------------------- #
try:
    import psutil
    import pystray
    import win32api
    import win32event
    import win32gui
    import win32process
    import winerror
    import pythoncom
    from PIL import Image, ImageDraw
    from pypresence import Presence
    import pypresence.exceptions as pexc
    from flp_parser import FLPWatcher, locate_flp
except Exception as _exc:
    log.critical("Missing dependency or import failure: %s", _exc, exc_info=True)
    message_box(f"{APP_NAME} could not start:\n{_exc}\n\n"
                f"Details are in {LOG_PATH}")
    sys.exit(1)

try:  # Optional: audio-output detection
    import comtypes
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
    PYCAW_OK = True
except Exception as _exc:
    PYCAW_OK = False
    log.warning("pycaw unavailable, audio detection disabled: %s", _exc)


class _Never(Exception):
    """Placeholder for pypresence exceptions missing in older versions."""


InvalidID = getattr(pexc, "InvalidID", _Never)
DiscordNotFound = getattr(pexc, "DiscordNotFound", _Never)
InvalidPipe = getattr(pexc, "InvalidPipe", _Never)
PipeClosed = getattr(pexc, "PipeClosed", _Never)
DISCORD_GONE = (DiscordNotFound, InvalidPipe, PipeClosed, FileNotFoundError,
                ConnectionRefusedError, ConnectionResetError, BrokenPipeError)


# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #
def _merge(base: dict, override: dict) -> None:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value


def load_config() -> tuple[dict, Optional[str]]:
    """Return (config, error_message). Never raises."""
    cfg = copy.deepcopy(DEFAULT_CONFIG)

    if not CONFIG_PATH.exists():
        try:
            CONFIG_PATH.write_text(json.dumps(DEFAULT_CONFIG, indent=2), encoding="utf-8")
            log.info("Created default config at %s", CONFIG_PATH)
        except OSError as exc:
            log.error("Could not create default config: %s", exc)
    else:
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("top-level JSON value must be an object")
            _merge(cfg, data)
        except (OSError, ValueError) as exc:  # JSONDecodeError is a ValueError
            err = f"Invalid config.json: {exc}"
            log.error(err)
            return copy.deepcopy(DEFAULT_CONFIG) | {"client_id": DEFAULT_CLIENT_ID}, err

    level = getattr(logging, str(cfg.get("log_level", "INFO")).upper(), logging.INFO)
    log.setLevel(level)

    cid = str(cfg.get("client_id", "")).strip() or DEFAULT_CLIENT_ID
    cfg["client_id"] = cid
    if not cid.isdigit():
        err = "Missing or invalid Discord Client ID"
        log.error(err)
        return cfg, err
    return cfg, None


# --------------------------------------------------------------------------- #
# Tray icon
# --------------------------------------------------------------------------- #
_icon_cache: dict[bool, Any] = {}


def make_icon(error: bool = False):
    if error in _icon_cache:
        return _icon_cache[error]
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=(247, 147, 30, 255))
    for i, h in enumerate((18, 32, 24, 38)):          # little equalizer bars
        x = 14 + i * 10
        d.rounded_rectangle((x, 48 - h, x + 6, 48), radius=3, fill="white")
    if error:                                          # red warning badge
        d.ellipse((32, 32, 62, 62), fill=(220, 38, 38, 255), outline="white", width=3)
        d.rectangle((45, 39, 49, 50), fill="white")
        d.ellipse((44, 52, 50, 58), fill="white")
    _icon_cache[error] = img
    return img


# --------------------------------------------------------------------------- #
# FL Studio detection
# --------------------------------------------------------------------------- #
def fl_pids() -> set[int]:
    pids: set[int] = set()
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            if (proc.info.get("name") or "").lower() in FL_PROCESSES:
                pids.add(proc.info["pid"])
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return pids


def fl_window_state(pids: set[int]) -> tuple[Optional[str], bool]:
    """Return (project_name or None, FL window is focused)."""
    focused = False
    try:
        _, fg_pid = win32process.GetWindowThreadProcessId(win32gui.GetForegroundWindow())
        focused = fg_pid in pids
    except Exception:
        pass

    titles: list[str] = []

    def collect(hwnd, _):
        try:
            if win32gui.IsWindowVisible(hwnd):
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if pid in pids:
                    text = win32gui.GetWindowText(hwnd)
                    if text:
                        titles.append(text)
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(collect, None)
    except Exception as exc:
        log_once("enumwin", logging.WARNING, "EnumWindows failed: %s", exc)

    for title in titles:
        m = TITLE_RE.match(title)
        if m:
            name = m.group("name").strip().rstrip("*").strip()
            if name.lower().endswith(".flp"):
                name = name[:-4]
            return (name or None), focused
    return None, focused


def fl_audio_active(pids: set[int]) -> Optional[bool]:
    """True/False if FL's audio session is producing sound, None if unknown."""
    if not PYCAW_OK:
        return None
    try:
        for session in AudioUtilities.GetAllSessions():
            if session.ProcessId not in pids or session.State != 1:
                continue
            try:
                meter = session._ctl.QueryInterface(IAudioMeterInformation)
                for _ in range(3):
                    if meter.GetPeakValue() > 0.001:
                        return True
                    time.sleep(0.05)
            except Exception:
                return True  # active session but no meter: assume playing
        return False
    except Exception as exc:
        log_once("pycaw", logging.WARNING, "Audio detection failed: %s", exc)
        return None


# --------------------------------------------------------------------------- #
# Application state
# --------------------------------------------------------------------------- #
class App:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.icon: Any = None
        self.worker: Optional[threading.Thread] = None
        self.config, self.config_error = load_config()
        self.config_dirty = False
        self.hide_project = bool(self.config.get("hide_project_name"))
        self.hide_bpm = bool(self.config.get("hide_bpm"))
        self.status = self.config_error or "Starting..."
        self.error = bool(self.config_error)

    # ---- status / tray ----------------------------------------------------
    def set_status(self, text: str, error: bool = False) -> None:
        with self.lock:
            if (text, error) == (self.status, self.error):
                return
            self.status, self.error = text, error
        log.info("Status: %s%s", text, " [ERROR]" if error else "")
        self.refresh_tray()

    def refresh_tray(self) -> None:
        icon = self.icon
        if icon is None:
            return
        try:
            icon.icon = make_icon(self.error)
            icon.title = f"{APP_NAME}\n{self.status}"[:120]
            icon.update_menu()
        except Exception as exc:
            log.debug("Tray refresh failed: %s", exc)

    def menu_status_text(self) -> str:
        return ("Status: " + self.status[:80]).replace("&", "&&")

    # ---- config -----------------------------------------------------------
    def snapshot_config(self) -> tuple[dict, Optional[str]]:
        with self.lock:
            return self.config, self.config_error

    def take_dirty(self) -> bool:
        with self.lock:
            dirty, self.config_dirty = self.config_dirty, False
            return dirty

    def sleep(self, seconds: float) -> None:
        self.wake.wait(seconds)
        self.wake.clear()

    # ---- tray actions -----------------------------------------------------
    def toggle_hide_project(self, icon=None, item=None) -> None:
        self.hide_project = not self.hide_project
        self.wake.set()

    def toggle_hide_bpm(self, icon=None, item=None) -> None:
        self.hide_bpm = not self.hide_bpm
        self.wake.set()

    def open_invite(self, icon=None, item=None) -> None:
        url = str(self.config.get("discord_invite_url") or DEFAULT_INVITE)
        try:
            webbrowser.open(url)
        except Exception:
            log.exception("Could not open invite link")

    def open_log(self, icon=None, item=None) -> None:
        try:
            LOG_PATH.touch(exist_ok=True)
            os.startfile(str(LOG_PATH))  # type: ignore[attr-defined]
        except Exception:
            log.exception("os.startfile failed for log; trying notepad")
            try:
                subprocess.Popen(["notepad.exe", str(LOG_PATH)])
            except Exception:
                log.exception("Could not open log file")

    def reload_config(self, icon=None, item=None) -> None:
        cfg, err = load_config()
        with self.lock:
            self.config, self.config_error = cfg, err
            self.config_dirty = True
            self.hide_project = bool(cfg.get("hide_project_name"))
            self.hide_bpm = bool(cfg.get("hide_bpm"))
        if err:
            self.set_status(err, True)
        else:
            log.info("config.json reloaded")
            self.set_status("Config reloaded", False)
        self.wake.set()

    def quit(self, icon=None, item=None) -> None:
        log.info("Quit requested")
        self.stop.set()
        self.wake.set()
        if self.worker and self.worker.is_alive():
            self.worker.join(timeout=3)
        try:
            (icon or self.icon).stop()
        except Exception:
            pass

    def on_ready(self, icon) -> None:
        icon.visible = True
        self.worker = threading.Thread(target=rpc_worker, args=(self,), name="rpc-worker", daemon=True)
        self.worker.start()


# --------------------------------------------------------------------------- #
# Presence building
# --------------------------------------------------------------------------- #
def safe_format(template: str, fallback: str, **kwargs: str) -> str:
    try:
        return str(template).format(**kwargs)
    except Exception as exc:
        log_once("fmt:" + str(template), logging.ERROR, "Bad format string %r: %s", template, exc)
        return fallback.format(**kwargs)


def clip(text: str, fallback: str = "FL Studio") -> str:
    text = (text or "").strip()
    return text[:128] if len(text) >= 2 else fallback


def build_payload(app: App, cfg: dict, project: str, state_key: str,
                  info, start_ts: float) -> dict:
    shown = SECRET if app.hide_project else project
    label = cfg["status_text"].get(state_key, state_key)

    parts = [label]
    if info is not None:
        if info.tempo_text and not app.hide_bpm:
            parts.append(f"{info.tempo_text} BPM")
        if info.time_signature:
            parts.append(info.time_signature)

    payload: dict[str, Any] = {
        "details": clip(safe_format(cfg["details_format"], "Working on {project}", project=shown)),
        "state": clip(" \u2022 ".join(parts)),
        "start": int(start_ts),
        "large_image": cfg.get("large_image_key") or None,
        "large_text": cfg.get("large_image_text") or None,
        "small_image": cfg["small_image_keys"].get(state_key) or None,
        "small_text": label,
    }

    url = str(cfg.get("discord_invite_url") or DEFAULT_INVITE).strip()
    if cfg.get("show_discord_button") and url.startswith("https://"):
        payload["buttons"] = [{
            "label": str(cfg.get("discord_button_label") or "Join Discord Community")[:32],
            "url": url,
        }]
    return {k: v for k, v in payload.items() if v is not None}


def safe_close(rpc) -> None:
    if rpc is None:
        return
    for action in ("clear", "close"):
        try:
            getattr(rpc, action)()
        except Exception:
            pass


# --------------------------------------------------------------------------- #
# Worker loop
# --------------------------------------------------------------------------- #
def rpc_worker(app: App) -> None:
    for init in (pythoncom.CoInitialize,
                 (comtypes.CoInitialize if PYCAW_OK else (lambda: None))):
        try:
            init()
        except Exception:
            pass
    asyncio.set_event_loop(asyncio.new_event_loop())

    watcher = FLPWatcher()
    rpc = None
    last_sent = 0.0
    session_project: Optional[str] = None
    session_start = time.time()
    path_cache: dict[str, Any] = {}
    retry_at: dict[str, float] = {}

    log.info("Worker started")
    while not app.stop.is_set():
        interval = 3.0
        try:
            if app.take_dirty():
                safe_close(rpc)
                rpc = None

            cfg, cfg_err = app.snapshot_config()
            if cfg_err:
                safe_close(rpc)
                rpc = None
                app.set_status(cfg_err, True)
                app.sleep(5)
                continue

            pids = fl_pids()
            if not pids:
                safe_close(rpc)
                rpc, session_project = None, None
                app.set_status("Waiting for FL Studio...")
                app.sleep(3)
                continue

            if rpc is None:
                rpc = Presence(cfg["client_id"])
                rpc.connect()
                log.info("Connected to Discord")
                last_sent = 0.0

            title_project, focused = fl_window_state(pids)
            project = title_project or UNTITLED
            if project != session_project:
                session_project, session_start = project, time.time()

            # --- tempo / time signature from the .flp file ---
            info = None
            if project != UNTITLED:
                path = path_cache.get(project)
                if path is not None and not path.exists():
                    path = path_cache[project] = None
                if path is None and time.time() >= retry_at.get(project, 0):
                    path = locate_flp(project, cfg.get("project_folders", []))
                    path_cache[project] = path
                    if path is None:
                        retry_at[project] = time.time() + 60
                        log_once("nf:" + project, logging.WARNING,
                                 ".flp file for '%s' not found (is it saved?)", project)
                if path is not None:
                    info = watcher.read(path)

            # --- active / idle ---
            audio = fl_audio_active(pids) if cfg.get("audio_detection") else None
            state_key = "playing" if audio else ("cooking" if focused else "idle")

            gap = time.time() - last_sent
            if gap < 5:
                app.stop.wait(5 - gap)

            payload = build_payload(app, cfg, project, state_key, info, session_start)
            rpc.update(**payload)
            last_sent = time.time()
            shown = SECRET if app.hide_project else project
            app.set_status(f"Connected - {cfg['status_text'].get(state_key, state_key)} ({shown})")
            interval = max(15.0, float(cfg.get("update_interval_seconds", 15)))

        except InvalidID:
            log.error("Discord rejected the Client ID", exc_info=True)
            safe_close(rpc)
            rpc = None
            app.set_status("Invalid Discord Client ID", True)
            interval = 30
        except DISCORD_GONE as exc:
            log_once(f"gone:{type(exc).__name__}", logging.INFO,
                     "Discord not reachable (%s); will keep retrying", type(exc).__name__)
            safe_close(rpc)
            rpc = None
            app.set_status("Waiting for Discord...")
            interval = 5
        except Exception as exc:
            log.exception("Unexpected error in worker loop")
            safe_close(rpc)
            rpc = None
            app.set_status(f"Error: {type(exc).__name__}: {exc}", True)
            interval = 10

        app.sleep(interval)

    safe_close(rpc)
    log.info("Worker stopped")


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
def acquire_single_instance():
    try:
        handle = win32event.CreateMutex(None, False, "Local\\flrpc_SingleInstance")
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            return None
        return handle
    except Exception:
        log.exception("Single-instance check failed; continuing")
        return True


def main() -> None:
    mutex = acquire_single_instance()
    if mutex is None:
        message_box(f"{APP_NAME} is already running (check the system tray).")
        return

    log.info("=== %s starting (config: %s) ===", APP_NAME, CONFIG_PATH)
    app = App()

    menu = pystray.Menu(
        pystray.MenuItem(lambda item: app.menu_status_text(), None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Hide Project Name", app.toggle_hide_project,
                         checked=lambda item: app.hide_project),
        pystray.MenuItem("Hide Tempo (BPM)", app.toggle_hide_bpm,
                         checked=lambda item: app.hide_bpm),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Join Discord Server", app.open_invite),
        pystray.MenuItem("View Error Log", app.open_log),
        pystray.MenuItem("Reload config.json", app.reload_config),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", app.quit),
    )
    app.icon = pystray.Icon("flrpc", make_icon(app.error), APP_NAME, menu)
    app.icon.run(setup=app.on_ready)
    log.info("Exited cleanly")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.critical("Fatal error in main()", exc_info=True)
        message_box(f"{APP_NAME} crashed. See {LOG_PATH} for details.")
        sys.exit(1)
