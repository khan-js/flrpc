"""
flp_parser.py - FL Studio project (.flp) helpers.

* locate_flp()  - find the .flp file on disk for a given project name
                  (Image-Line registry MRU -> Windows Recent shortcuts -> folders).
* parse_flp()   - read Tempo (BPM) and Time Signature using pyflp.
* FLPWatcher    - re-reads a project automatically whenever it is saved.
"""
from __future__ import annotations

import logging
import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Optional

log = logging.getLogger("fl_rpc.flp")

try:  # Windows-only modules; keep the module importable elsewhere for tests.
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]

try:
    import pyflp
except Exception as _exc:  # pragma: no cover
    pyflp = None  # type: ignore[assignment]
    log.error("pyflp could not be imported: %s", _exc)


class FLPParseError(Exception):
    """Raised when a .flp file cannot be read or parsed."""


@dataclass(frozen=True)
class FLPInfo:
    tempo: Optional[float] = None
    time_signature: Optional[str] = None

    @property
    def tempo_text(self) -> Optional[str]:
        if self.tempo is None:
            return None
        return f"{self.tempo:.2f}".rstrip("0").rstrip(".")


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
def _first_attr(obj: object, names: Iterable[str]):
    for name in names:
        try:
            value = getattr(obj, name, None)
        except Exception:
            value = None
        if value not in (None, 0):
            return value
    return None


def _extract_tempo(project) -> Optional[float]:
    main = getattr(project, "main", None)
    for holder, attr in ((project, "tempo"), (main, "bpm"), (project, "bpm")):
        if holder is None:
            continue
        try:
            value = getattr(holder, attr, None)
            if value is not None:
                tempo = float(value)
                if 10.0 <= tempo <= 999.0:
                    return tempo
        except Exception:
            continue
    return None


def _extract_time_signature(project) -> Optional[str]:
    candidates = []
    for holder in (project, getattr(project, "main", None)):
        if holder is None:
            continue
        for attr in ("time_signature", "time_sign", "timesig"):
            try:
                ts = getattr(holder, attr, None)
            except Exception:
                ts = None
            if ts is not None:
                candidates.append(ts)
    for ts in candidates:
        num = _first_attr(ts, ("num", "numerator"))
        den = _first_attr(ts, ("beat", "denominator", "den"))
        if num and den:
            try:
                return f"{int(num)}/{int(den)}"
            except (TypeError, ValueError):
                continue
    return None


def parse_flp(path: Path, retries: int = 3) -> FLPInfo:
    """Parse *path* and return its tempo / time signature.

    The file is copied to a temp location first so we never fight FL Studio
    for a file lock while it is saving.
    """
    if pyflp is None:
        raise FLPParseError("pyflp is not installed")

    last_exc: Optional[BaseException] = None
    for attempt in range(retries):
        tmp_dir = tempfile.mkdtemp(prefix="flrpc_")
        try:
            tmp_file = Path(tmp_dir) / "project.flp"
            shutil.copy2(path, tmp_file)
            project = pyflp.parse(str(tmp_file))
            return FLPInfo(
                tempo=_extract_tempo(project),
                time_signature=_extract_time_signature(project),
            )
        except (PermissionError, OSError) as exc:
            last_exc = exc
            time.sleep(0.5 * (attempt + 1))
        except Exception as exc:  # pyflp raises many custom exception types
            raise FLPParseError(f"{type(exc).__name__}: {exc}") from exc
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
    raise FLPParseError(f"Could not read {path}: {last_exc}")


class FLPWatcher:
    """Caches parse results and re-parses only when the file changes on disk."""

    def __init__(self) -> None:
        self._path: Optional[Path] = None
        self._key: Optional[tuple] = None
        self._failed_key: Optional[tuple] = None
        self._info: Optional[FLPInfo] = None

    def read(self, path: Path) -> Optional[FLPInfo]:
        try:
            st = path.stat()
        except OSError as exc:
            log.error("Cannot stat %s: %s", path, exc)
            return None

        if self._path != path:
            self._path, self._key, self._failed_key, self._info = path, None, None, None

        key = (st.st_mtime_ns, st.st_size)
        if key == self._key:
            return self._info
        if key == self._failed_key:
            return self._info  # already logged; keep last good data

        try:
            info = parse_flp(path)
        except FLPParseError as exc:
            log.error("Failed to read .flp '%s': %s", path, exc)
            self._failed_key = key
            return self._info
        self._key, self._info = key, info
        log.info("Parsed %s -> tempo=%s, time signature=%s",
                 path.name, info.tempo_text, info.time_signature)
        return info


# --------------------------------------------------------------------------- #
# Locating the .flp file
# --------------------------------------------------------------------------- #
def _registry_flp_paths(max_depth: int = 5) -> Iterator[str]:
    """Yield every string that looks like an .flp path under HKCU\\Software\\Image-Line."""
    if winreg is None:
        return

    def walk(path: str, depth: int) -> Iterator[str]:
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
        except OSError:
            return
        with key:
            i = 0
            while True:
                try:
                    _name, value, _type = winreg.EnumValue(key, i)
                except OSError:
                    break
                i += 1
                values: list = []
                if isinstance(value, str):
                    values = [value]
                elif isinstance(value, list):
                    values = [v for v in value if isinstance(v, str)]
                elif isinstance(value, bytes):
                    values = value.decode("utf-16-le", errors="ignore").split("\x00")
                for v in values:
                    if v.lower().endswith(".flp"):
                        yield v
            if depth < max_depth:
                j = 0
                while True:
                    try:
                        sub = winreg.EnumKey(key, j)
                    except OSError:
                        break
                    j += 1
                    yield from walk(f"{path}\\{sub}", depth + 1)

    yield from walk(r"Software\Image-Line", 0)


def _recent_shortcut_targets(stem_lower: str) -> Iterator[str]:
    """Resolve Windows 'Recent' shortcuts (<name>.flp.lnk) to real paths."""
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return
    recent = Path(appdata) / "Microsoft" / "Windows" / "Recent"
    try:
        entries = list(os.scandir(recent))
    except OSError:
        return
    try:
        import win32com.client  # type: ignore
        shell = win32com.client.Dispatch("WScript.Shell")
    except Exception as exc:
        log.debug("WScript.Shell unavailable: %s", exc)
        return
    for entry in entries:
        name = entry.name.lower()
        if name == f"{stem_lower}.flp.lnk":
            try:
                target = shell.CreateShortCut(entry.path).TargetPath
                if target:
                    yield target
            except Exception as exc:
                log.debug("Could not resolve %s: %s", entry.path, exc)


def _default_project_folders(extra: Iterable[str]) -> list[Path]:
    home = Path.home()
    folders = [Path(p) for p in extra if p]
    for docs in (home / "Documents", home / "OneDrive" / "Documents"):
        folders.append(docs / "Image-Line" / "FL Studio" / "Projects")
    folders += [home / "Desktop", home / "Music", home / "Documents"]
    seen, unique = set(), []
    for f in folders:
        if str(f).lower() not in seen:
            seen.add(str(f).lower())
            unique.append(f)
    return unique


def _search_folder(folder: Path, filename_lower: str, max_depth: int = 4) -> Iterator[Path]:
    if not folder.is_dir():
        return
    base_depth = len(folder.parts)
    for root, dirs, files in os.walk(folder):
        depth = len(Path(root).parts) - base_depth
        dirs[:] = [d for d in dirs if d.lower() != "backup" and not d.startswith(".")]
        if depth >= max_depth:
            dirs[:] = []
        for f in files:
            if f.lower() == filename_lower:
                yield Path(root) / f


def locate_flp(project_name: str, extra_folders: Iterable[str] = ()) -> Optional[Path]:
    """Return the most recently modified .flp whose name matches *project_name*."""
    stem = project_name.strip().lower()
    if stem.endswith(".flp"):
        stem = stem[:-4]
    filename = f"{stem}.flp"

    def matching(paths: Iterable) -> list[Path]:
        out = []
        for p in paths:
            pp = Path(p)
            if pp.name.lower() == filename:
                try:
                    if pp.is_file():
                        out.append(pp)
                except OSError:
                    pass
        return out

    stages = (
        lambda: matching(_registry_flp_paths()),
        lambda: matching(_recent_shortcut_targets(stem)),
        lambda: [p for f in _default_project_folders(extra_folders)
                 for p in _search_folder(f, filename)],
    )
    for stage in stages:
        try:
            found = stage()
        except Exception as exc:
            log.error("Project lookup stage failed: %s", exc, exc_info=True)
            continue
        if found:
            return max(found, key=lambda p: p.stat().st_mtime)
    return None
