"""
storage.py - Config + wallpaper library persistence.

Layout on disk (all per-user, no admin rights needed):

    %LOCALAPPDATA%\\LiveDesk\\
        config.json               settings + which wallpaper is on which monitor
        livedesk.log
        library\\<id>\\
            livedesk.json         WallpaperItem metadata (one per wallpaper)
            thumbnail.png         generated or imported preview
            ...                   copied/extracted wallpaper files (web pages,
                                  imported Lively .zip contents, copied media)

Rules kept from Kevin's other apps:
  * atomic write-then-rename for every JSON file;
  * config is always merged over DEFAULT_CONFIG on load, so a partial, old or
    hand-edited file never crashes the app, and deleting it is always safe;
  * dataclass records.
"""
from __future__ import annotations

import copy
import json
import logging
import os
import shutil
import sys
import uuid
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from theme import APP_ID

log = logging.getLogger("storage")

# ------------------------------------------------------------------ paths ---
def _data_root() -> Path:
    override = os.environ.get("LIVEDESK_DATA_DIR")       # tests / portable use
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / APP_ID
    return Path.home() / f".{APP_ID.lower()}"


DATA_DIR = _data_root()
LIBRARY_DIR = DATA_DIR / "library"
CONFIG_PATH = DATA_DIR / "config.json"
LOG_PATH = DATA_DIR / "livedesk.log"


def resource_dir() -> Path:
    """Folder holding bundled read-only assets (icon, samples, manual) - next
    to main.py from source, or PyInstaller's _internal folder when frozen."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


# ---------------------------------------------------------------- helpers ---
def atomic_write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _strip_json_comments(text: str) -> str:
    """Removes // and /* */ comments and trailing commas outside strings.
    Lively's own parser accepts these, and some wallpapers ship them (The
    Hill's LivelyProperties.json starts with a // comment)."""
    out, i, n, in_str, esc = [], 0, len(text), False, False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            i += 1
        elif ch == '"':
            in_str = True
            out.append(ch)
            i += 1
        elif text.startswith("//", i):
            while i < n and text[i] not in "\r\n":
                i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
        else:
            out.append(ch)
            i += 1
    import re
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


def read_json(path: Path, default=None, lenient: bool = False):
    """lenient=True also accepts comments / trailing commas (Lively files)."""
    if lenient:
        try:
            with open(path, "r", encoding="utf-8-sig") as fh:
                return json.loads(_strip_json_comments(fh.read()))
        except (OSError, ValueError):
            return default
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:   # -sig: Lively files often carry a BOM
            return json.load(fh)
    except (OSError, ValueError):
        return default


# ----------------------------------------------------------------- config ---
DEFAULT_CONFIG: Dict = {
    "appearance": "dark",            # dark | light | system
    "arrangement": "per",            # per (each monitor its own) | duplicate | span
    "assignments": {},               # per: {monitor device name: wallpaper id}
    "shared_wallpaper": None,        # duplicate/span: wallpaper id
    "scaling": "fill",               # fill (cover, crops) | fit (letterbox) | stretch
    "volume": 50,
    "mute": True,
    "interactive_input": True,
    "graphics_scale": 1.0,           # web wallpaper render resolution: 1.0 / 0.75 / 0.5 / 0.35
    "fps_limit": 0,                  # 0 = no limit, else max frames per second for web wallpapers       # forward desktop mouse input to web wallpapers
    "pause_on_maximized": True,      # an app window is maximized on that monitor
    "pause_on_fullscreen": True,     # a fullscreen app / game is running
    "pause_all_monitors": False,     # pause every monitor, not just the covered one
    "pause_on_battery": False,
    "paused_by_user": False,         # tray "Pause all" - remembered across restarts
    "run_at_startup": False,
    "close_to_tray": True,           # legacy (v1.0-1.2 builds); migrated to close_action
    "close_action": "ask",           # what the window's X does: ask | tray | exit
    "copy_into_library": False,      # copy added video/GIF files instead of linking them
    "window_geometry": None,         # [x, y, w, h] in logical px
    "window_maximized": False,
    "seen_tray_tip": False,
    "samples_installed": False,      # legacy (v1.0-1.1); kept so old configs still merge
    "installed_samples": [],         # sample folder names already copied into the library
    "lively_import_offered": False,  # first-run "import your Lively wallpapers?" question asked
}


def load_config() -> Dict:
    cfg = copy.deepcopy(DEFAULT_CONFIG)          # never share the defaults' inner dicts
    raw = read_json(CONFIG_PATH, {})
    if isinstance(raw, dict):
        for k, v in raw.items():
            if k in DEFAULT_CONFIG:
                cfg[k] = v
    if not isinstance(cfg.get("assignments"), dict):
        cfg["assignments"] = {}
    if isinstance(raw, dict) and "close_action" not in raw and raw.get("close_to_tray") is False:
        cfg["close_action"] = "exit"          # someone had turned "close to tray" off in an older build
    if cfg.get("close_action") not in ("ask", "tray", "exit"):
        cfg["close_action"] = "ask"
    return cfg


def save_config(cfg: Dict) -> bool:
    """Writes the config. Never raises: a locked or full disk (antivirus,
    OneDrive) is logged and the app keeps running with its in-memory settings."""
    try:
        atomic_write_json(CONFIG_PATH, cfg)
        return True
    except OSError as e:
        log.warning("Couldn't save settings: %s", e)
        return False


# ---------------------------------------------------------------- library ---
VIDEO_EXT = {".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".wmv", ".mpg", ".mpeg"}
GIF_EXT = {".gif"}
PICTURE_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
WEB_EXT = {".html", ".htm"}

TYPE_LABELS = {
    "video": "Video",
    "gif": "GIF",
    "picture": "Picture",
    "web": "Interactive",
    "url": "Web page",
}

# Lively's WallpaperType enum, in declaration order - LivelyInfo.json stores it
# either as this integer or as the name (see DECISIONS.md D6).
_LIVELY_TYPES = ["app", "web", "webaudio", "url", "bizhawk", "unity", "godot",
                 "video", "gif", "unityaudio", "videostream", "picture"]
_LIVELY_SUPPORTED = {"web": "web", "webaudio": "web", "url": "url",
                     "video": "video", "gif": "gif", "picture": "picture"}


class LibraryError(Exception):
    pass


# -------------------------------------------------- installed Lively copies ---
def find_lively_libraries() -> List[Path]:
    """Library folders of Lively Wallpaper installs on this PC that contain
    wallpapers. Covers the Microsoft Store (MSIX) install, whose files are
    redirected into its package's LocalCache, the classic installer, and a
    custom library folder set in Lively's Settings.json."""
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return []
    local = Path(local)
    app_dirs = [local / "Lively Wallpaper"]
    pkgs = local / "Packages"
    if pkgs.is_dir():
        app_dirs += sorted(p / "LocalCache" / "Local" / "Lively Wallpaper"
                           for p in pkgs.glob("*rocksdanister.LivelyWallpaper_*"))
    found: List[Path] = []
    for app in app_dirs:
        candidates = [app / "Library"]
        settings = read_json(app / "Settings.json", {}) or {}
        custom = settings.get("WallpaperDir") if isinstance(settings, dict) else None
        if custom:
            candidates.append(Path(custom))
        for lib in candidates:
            try:
                ok = (lib / "wallpapers").is_dir() and any((lib / "wallpapers").glob("*/LivelyInfo.json"))
            except OSError:
                ok = False
            if ok and lib.resolve() not in [f.resolve() for f in found]:
                found.append(lib)
    return found


def count_lively_wallpapers(lib: Path) -> int:
    try:
        return sum(1 for _ in (Path(lib) / "wallpapers").glob("*/LivelyInfo.json"))
    except OSError:
        return 0


def _lively_saved_properties(lib_root: Path, folder_id: str) -> Optional[dict]:
    """Lively keeps per-screen customized values in
    SaveData/wpdata/<id>/<screen n>/LivelyProperties.json. Takes screen 1
    (or the first one found)."""
    base = lib_root / "SaveData" / "wpdata" / folder_id
    if not base.is_dir():
        return None
    files = sorted(base.glob("*/LivelyProperties.json"), key=lambda p: (p.parent.name != "1", p.parent.name))
    for f in files:
        data = read_json(f)
        if isinstance(data, dict) and data:
            return data
    return None


@dataclass
class WallpaperItem:
    id: str
    title: str
    type: str                         # video | gif | picture | web | url
    source: str                       # file name inside folder, absolute path, or URL
    is_absolute: bool = False
    thumbnail: str = ""               # file name inside folder ("" = none yet)
    author: str = ""
    description: str = ""
    added: str = ""
    builtin: bool = False             # shipped sample
    lively_properties: bool = False   # folder has LivelyProperties.json
    origin: str = ""                  # "lively:<folder id>" (from Lively) or "builtin:<sample folder>"
    license: str = ""                 # short license / credit line for third-party wallpapers
    url: str = ""                     # project / author page
    mouse_input: bool = True          # False = never send desktop mouse input to this wallpaper
    rev: int = 1                      # built-ins: bumped when LiveDesk ships an improved version
    folder: str = field(default="", repr=False)   # runtime only, not saved

    # ---- derived ----
    @property
    def folder_path(self) -> Path:
        return Path(self.folder)

    @property
    def is_interactive(self) -> bool:
        return self.type in ("web", "url")

    def source_path(self) -> Optional[Path]:
        if self.type == "url":
            return None
        p = Path(self.source)
        return p if self.is_absolute else self.folder_path / p

    def thumbnail_path(self) -> Optional[Path]:
        if not self.thumbnail:
            return None
        p = self.folder_path / self.thumbnail
        return p if p.exists() else None

    def is_available(self) -> bool:
        if self.type == "url":
            return True
        sp = self.source_path()
        return bool(sp and sp.exists())

    def to_dict(self) -> Dict:
        d = asdict(self)
        d.pop("folder", None)
        return d

    def save(self) -> None:
        atomic_write_json(self.folder_path / "livedesk.json", self.to_dict())


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _new_folder() -> (str, Path):
    wid = uuid.uuid4().hex[:12]
    folder = LIBRARY_DIR / wid
    folder.mkdir(parents=True, exist_ok=False)
    return wid, folder


def detect_type(path: Path) -> Optional[str]:
    ext = path.suffix.lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in GIF_EXT:
        return "gif"
    if ext in PICTURE_EXT:
        return "picture"
    if ext in WEB_EXT:
        return "web"
    return None


class Library:
    """All wallpapers in LIBRARY_DIR. Cheap to rescan, so the UI just calls
    reload() after every change instead of keeping a cache in sync."""

    def __init__(self):
        LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
        self.items: Dict[str, WallpaperItem] = {}
        self.reload()

    # ------------------------------------------------------------ reading ---
    def reload(self) -> None:
        items = {}
        for folder in sorted(LIBRARY_DIR.iterdir()) if LIBRARY_DIR.exists() else []:
            if not folder.is_dir():
                continue
            raw = read_json(folder / "livedesk.json")
            if not isinstance(raw, dict):
                continue
            known = {k: v for k, v in raw.items() if k in WallpaperItem.__dataclass_fields__ and k != "folder"}
            try:
                item = WallpaperItem(**known)
            except TypeError:
                continue
            item.title = str(item.title or folder.name)       # a bad title must never break sorting
            item.folder = str(folder)
            item.id = folder.name                       # folder name is the truth
            items[item.id] = item
        self.items = items

    def sorted_items(self) -> List[WallpaperItem]:
        return sorted(self.items.values(), key=lambda i: (not i.builtin, i.added or "", i.title.lower()),
                      reverse=False)

    def get(self, wid: Optional[str]) -> Optional[WallpaperItem]:
        return self.items.get(wid) if wid else None

    # ------------------------------------------------------------- adding ---
    def add_file(self, path: Path, copy: bool = False, title: Optional[str] = None) -> WallpaperItem:
        path = Path(path)
        if not path.is_file():
            raise LibraryError(f"File not found: {path}")
        if path.suffix.lower() == ".zip":
            return self.import_zip(path)
        wtype = detect_type(path)
        if not wtype:
            raise LibraryError(f"Unsupported file type: {path.suffix or '(none)'}")
        if wtype == "web":
            # A single .html file - treat its folder as the wallpaper.
            return self.add_web_folder(path.parent, entry=path.name, title=title)
        wid, folder = _new_folder()
        if copy:
            shutil.copy2(path, folder / path.name)
            source, absolute = path.name, False
        else:
            source, absolute = str(path.resolve()), True
        item = WallpaperItem(id=wid, title=title or path.stem, type=wtype, source=source,
                             is_absolute=absolute, added=_now(), folder=str(folder))
        item.save()
        self.items[wid] = item
        return item

    def add_web_folder(self, folder_in: Path, entry: str = "index.html",
                       title: Optional[str] = None) -> WallpaperItem:
        folder_in = Path(folder_in)
        if (folder_in / "LivelyInfo.json").exists():
            return self._import_lively_folder(folder_in, copy=True)
        if not (folder_in / entry).exists():
            raise LibraryError(f"No {entry} in {folder_in}")
        wid, folder = _new_folder()
        shutil.copytree(folder_in, folder, dirs_exist_ok=True)
        item = WallpaperItem(id=wid, title=title or folder_in.name, type="web", source=entry,
                             added=_now(), folder=str(folder),
                             lively_properties=(folder / "LivelyProperties.json").exists())
        item.save()
        self.items[wid] = item
        return item

    def add_url(self, url: str, title: Optional[str] = None) -> WallpaperItem:
        url = url.strip()
        if not url.lower().startswith(("http://", "https://")):
            url = "https://" + url
        wid, folder = _new_folder()
        item = WallpaperItem(id=wid, title=title or url.split("//", 1)[-1].split("/", 1)[0],
                             type="url", source=url, added=_now(), folder=str(folder))
        item.save()
        self.items[wid] = item
        return item

    def import_zip(self, zip_path: Path) -> WallpaperItem:
        """Imports a Lively Wallpaper .zip (LivelyInfo.json at its root or one
        folder down). Anything else with an index.html is imported as a plain
        interactive web wallpaper."""
        zip_path = Path(zip_path)
        try:
            zf = zipfile.ZipFile(zip_path)
        except zipfile.BadZipFile as e:
            raise LibraryError(f"Not a valid .zip file: {e}") from e
        wid, folder = _new_folder()
        try:
            with zf:
                root = folder.resolve()
                for member in zf.infolist():
                    target = (folder / member.filename).resolve()
                    if not str(target).startswith(str(root)):      # zip-slip guard
                        raise LibraryError("The zip contains unsafe paths.")
                zf.extractall(folder)
            base = folder
            if not (base / "LivelyInfo.json").exists() and not (base / "index.html").exists():
                subs = [d for d in folder.iterdir() if d.is_dir()]
                if len(subs) == 1:
                    base = subs[0]
            if (base / "LivelyInfo.json").exists():
                item = self._item_from_lively(base, wid, folder)
            elif (base / "index.html").exists():
                rel = base.relative_to(folder) / "index.html"
                item = WallpaperItem(id=wid, title=zip_path.stem, type="web", source=rel.as_posix(),
                                     added=_now(), folder=str(folder))
            else:
                raise LibraryError("No LivelyInfo.json or index.html found in the zip.")
            item.save()
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        self.items[wid] = item
        return item

    def _import_lively_folder(self, src: Path, copy: bool = True, origin: str = "") -> WallpaperItem:
        wid, folder = _new_folder()
        try:
            shutil.copytree(src, folder, dirs_exist_ok=True)
            item = self._item_from_lively(folder, wid, folder)
            item.origin = origin
            item.save()
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        self.items[wid] = item
        return item

    @staticmethod
    def _item_from_lively(base: Path, wid: str, folder: Path) -> WallpaperItem:
        info = read_json(base / "LivelyInfo.json", {}, lenient=True) or {}
        if not isinstance(info, dict):
            raise LibraryError("This Lively wallpaper's LivelyInfo.json isn't in the expected format.")
        raw_type = info.get("Type", 1)
        if isinstance(raw_type, int):
            lively_type = _LIVELY_TYPES[raw_type] if 0 <= raw_type < len(_LIVELY_TYPES) else "?"
        else:
            lively_type = str(raw_type).lower()
        wtype = _LIVELY_SUPPORTED.get(lively_type)
        if not wtype:
            raise LibraryError(
                f"This Lively wallpaper is the '{lively_type}' type (an app or game). "
                "LiveDesk supports video, GIF, picture and web wallpapers.")
        file_name = str(info.get("FileName") or "")
        absolute = bool(info.get("IsAbsolutePath"))
        rel_base = base.relative_to(folder)
        if wtype == "url":
            source = file_name
        elif absolute:
            source = file_name
        else:
            source = (rel_base / file_name).as_posix()
        thumb = ""
        for key in ("Thumbnail", "Preview"):
            t = info.get(key)
            if t and isinstance(t, str) and (base / Path(t).name).exists() and Path(t).suffix.lower() in PICTURE_EXT | GIF_EXT:
                thumb = (rel_base / Path(t).name).as_posix()
                break
        return WallpaperItem(
            id=wid, title=str(info.get("Title") or base.name), type=wtype, source=source,
            is_absolute=absolute and wtype != "url", thumbnail=thumb,
            author=str(info.get("Author") or ""), description=str(info.get("Desc") or ""),
            added=_now(), folder=str(folder),
            lively_properties=(base / "LivelyProperties.json").exists(),
        )

    # ----------------------------------------------------------- changing ---
    def rename(self, wid: str, title: str) -> None:
        item = self.items.get(wid)
        if item and title.strip():
            item.title = title.strip()
            item.save()

    def set_mouse_input(self, wid: str, enabled: bool) -> None:
        item = self.items.get(wid)
        if item:
            item.mouse_input = bool(enabled)
            item.save()

    def set_thumbnail(self, wid: str, file_name: str) -> None:
        item = self.items.get(wid)
        if item:
            item.thumbnail = file_name
            item.save()

    def delete(self, wid: str) -> None:
        item = self.items.pop(wid, None)
        if item:
            shutil.rmtree(item.folder_path, ignore_errors=True)

    # ------------------------------------------- Lively library import ---
    def imported_origins(self) -> set:
        return {i.origin for i in self.items.values() if i.origin}

    def import_lively_library(self, lib_root: Path) -> Dict[str, list]:
        """Imports every wallpaper in an installed Lively library (the folder
        holding wallpapers/ and SaveData/). Already-imported ones are skipped
        (matched by Lively's folder id), and the user's customized settings
        from SaveData/wpdata are carried over."""
        result = {"imported": [], "skipped": [], "failed": []}
        wall_dir = Path(lib_root) / "wallpapers"
        done = self.imported_origins()
        for src in sorted(wall_dir.iterdir()) if wall_dir.is_dir() else []:
            if not (src / "LivelyInfo.json").is_file():
                continue
            title = (read_json(src / "LivelyInfo.json", {}) or {}).get("Title") or src.name
            origin = f"lively:{src.name}"
            if origin in done:
                result["skipped"].append(title)
                continue
            try:
                item = self._import_lively_folder(src, origin=origin)
            except (LibraryError, OSError, ValueError) as e:
                result["failed"].append(f"{title}: {e}")
                continue
            saved = _lively_saved_properties(Path(lib_root), src.name)
            if saved:
                atomic_write_json(item.folder_path / "livedesk_properties.json", saved)
            result["imported"].append(item)
        return result

    # ------------------------------------------------------------ updates ---
    def update_builtins(self) -> List[str]:
        """Built-in wallpapers live as copies in the library, so a new LiveDesk
        version that improves one (higher "rev" in its livedesk.json) copies the
        new files over the user's copy. The user's own settings for it
        (livedesk_properties.json, mouse switch, name) are kept."""
        samples = resource_dir() / "samples"
        if not samples.is_dir():
            return []
        bundled = {}
        for src in samples.iterdir():
            raw = read_json(src / "livedesk.json", {}) or {}
            if raw:
                bundled[raw.get("origin") or f"builtin:{src.name}"] = (src, raw)
        updated = []
        for item in list(self.items.values()):
            if not item.builtin or item.origin not in bundled:
                continue
            src, raw = bundled[item.origin]
            if int(raw.get("rev", 1)) <= int(item.rev or 1):
                continue
            try:
                shutil.copytree(src, item.folder_path, dirs_exist_ok=True)
            except OSError:
                continue
            keep = {"id": item.id, "added": item.added, "builtin": True, "origin": item.origin,
                    "mouse_input": item.mouse_input, "title": item.title}
            atomic_write_json(item.folder_path / "livedesk.json", {**raw, **keep})
            updated.append(item.title)
        if updated:
            self.reload()
        return updated

    # -------------------------------------------------------------- reset ---
    def builtin_sample_names(self) -> List[str]:
        samples = resource_dir() / "samples"
        return sorted(d.name for d in samples.iterdir()
                      if d.is_dir() and (d / "livedesk.json").exists()) if samples.is_dir() else []

    def restore_builtins(self) -> int:
        """Settings > Reset: re-adds any built-in wallpaper that was removed and
        clears customizations (saved properties, mouse switch) on the rest.
        Returns how many were re-added."""
        for item in list(self.items.values()):
            if item.builtin:
                try:
                    (item.folder_path / "livedesk_properties.json").unlink()
                except OSError:
                    pass
                if not item.mouse_input:
                    item.mouse_input = True
                    item.save()
        before = len(self.items)
        self.install_samples([])
        return len(self.items) - before

    # ------------------------------------------------------------ samples ---
    def install_samples(self, already: List[str]) -> List[str]:
        """Copies bundled wallpapers (samples/) into the library. `already` is
        the config's installed_samples list: a sample is installed once, so a
        new app version adds its new samples but never re-adds ones the user
        deleted. Returns the folder names installed now."""
        samples = resource_dir() / "samples"
        added: List[str] = []
        if not samples.is_dir():
            return added
        present = {i.origin for i in self.items.values()}
        present |= {f"title:{i.title}" for i in self.items.values() if i.builtin}
        for src in sorted(samples.iterdir()):
            if not src.is_dir() or not (src / "livedesk.json").exists() or src.name in already:
                continue
            raw = read_json(src / "livedesk.json", {}) or {}
            origin = raw.get("origin") or f"builtin:{src.name}"
            if origin in present or f"title:{raw.get('title')}" in present:              # e.g. the same Lively wallpaper imported earlier
                added.append(src.name)
                continue
            wid, folder = _new_folder()
            try:
                shutil.copytree(src, folder, dirs_exist_ok=True)
                raw.update({"id": wid, "added": _now(), "builtin": True, "origin": origin})
                atomic_write_json(folder / "livedesk.json", raw)
            except OSError as e:                      # disk full / locked: skip, try again next start
                log.warning("Couldn't install built-in wallpaper %s: %s", src.name, e)
                shutil.rmtree(folder, ignore_errors=True)
                continue
            added.append(src.name)
        self.reload()
        return added
