"""launcher_core.py — Nukiroku PC-link launcher: pure logic.

Standard library only, no GUI imports, so every function here is
unit-testable on any OS. The Windows-facing shell (protocol
handling, tkinter dialogs, process spawning) lives in
nukiroku_launcher.py and calls into this module.

Design rules (Posaki, 2026-12-09; img added 2026-12-10):
  - The site passes a work number (nukiroku://launch/RJ123456),
    plus — since 2026-12-10 — the tile's thumbnail URL as an
    ?img= query, purely so the lazy-link dialog can SHOW which
    work is being linked. The work's title may ride along as a
    ?title= query so the dialog can SUGGEST folders whose names
    match it (title_candidates); a suggestion is never applied
    automatically, and the title is not stored either. A
    filesystem path never travels in the protocol URL; the app
    resolves the number through its own link table.
  - The link table lives only on the user's PC
    (%LOCALAPPDATA%\\Nukiroku Launcher\\links.json). Nothing is
    sent to any server.
  - Launching is not recording. This app knows nothing about
    Nukiroku's record flow; it only starts the work.
  - Users are NOT required to tidy their folders: several roots
    can be registered, and a work the scan cannot match can be
    linked by hand the first time it is launched.
"""
import json
import os
import re
import shutil
import struct
import time
import unicodedata
from urllib.parse import parse_qs, unquote, urlparse

SCHEME = "nukiroku"
APP_DIR_NAME = "Nukiroku Launcher"
DATA_ENV = "NUKIROKU_LAUNCHER_DATA"

# DLsite work numbers: RJ / VJ / BJ + 6 or more digits. The digits
# are kept verbatim (newer numbers carry a leading zero, e.g.
# RJ01058687 — that zero is part of the number). The prefix must
# not be preceded by an ASCII letter: without that boundary,
# "OBJ123456" would yield a phantom BJ123456 and "XRJ123456" a
# phantom RJ123456, and a scan could link the wrong game
# (hardening, Posaki 2026-12-10). A digit, a symbol or a
# Japanese character before the prefix is fine.
WORK_ID_RE = re.compile(r"(?<![A-Za-z])(RJ|VJ|BJ)(\d{6,})", re.IGNORECASE)

ARCHIVE_EXTS = {".zip", ".rar", ".7z"}
# Executables that are never the game itself (from PLAY LOG's
# find_launch know-how, re-implemented from its spec).
EXE_EXCLUDE_WORDS = (
    "unins", "setup", "config", "設定", "vcredist", "redist",
    "crash", "update", "helper",
)
KNOWN_LAUNCHER_NAMES = ("game.exe", "nw.exe", "rpg_rt.exe", "player.exe")
HTML_CANDIDATES = ("index.html", "game.html")
MAX_EXE_DEPTH = 6   # .exe search depth below the work folder
MAX_SCAN_DEPTH = 8  # folder scan depth below a registered root
MAX_SCAN_DIRS = 300_000  # folders one scan may visit before it stops


# ---------------------------------------------------------------- ids

def extract_work_id(text):
    """First DLsite work number in a name, normalised (upper-case
    prefix, digits verbatim), or None."""
    if not text:
        return None
    m = WORK_ID_RE.search(str(text))
    if not m:
        return None
    return m.group(1).upper() + m.group(2)


def parse_protocol_url(url):
    """Work number out of a protocol URL, or None.

    Accepts nukiroku://launch/RJ123456 (the form the site emits),
    and tolerates nukiroku:RJ123456 / a trailing slash / a query.
    """
    if not url:
        return None
    s = str(url).strip()
    if not s.lower().startswith(SCHEME + ":"):
        return None  # only our own scheme is ever honoured
    s = s[len(SCHEME) + 1:]
    # After the scheme, the id may sit in the host part
    # (nukiroku://RJ123456) or the path (nukiroku://launch/RJ…).
    parsed = urlparse("//" + s.lstrip("/"))
    for piece in (parsed.path or "", parsed.netloc or ""):
        wid = extract_work_id(unquote(piece))
        if wid:
            return wid
    return extract_work_id(s)


def _protocol_query(url, key):
    """First value of a query parameter on a protocol URL, or
    None. Only our own scheme is ever honoured; a missing or
    empty parameter yields None."""
    if not url:
        return None
    s = str(url).strip()
    if not s.lower().startswith(SCHEME + ":"):
        return None  # only our own scheme is ever honoured
    s = s[len(SCHEME) + 1:]
    parsed = urlparse("//" + s.lstrip("/"))
    values = parse_qs(parsed.query or "").get(key)
    if values and values[0]:
        return values[0]
    return None


def parse_protocol_image(url):
    """The ?img= thumbnail URL riding on a protocol URL, or
    None. The site attaches the thumbnail its tile is showing
    so the lazy-link dialog can display it next to the work
    number; the value is display-only data for the app, never
    a path and never stored. URLs without the parameter (older
    pages, hand-typed URLs) simply yield None."""
    return _protocol_query(url, "img")


def parse_protocol_title(url):
    """The ?title= work title riding on a protocol URL, or
    None. The site attaches the title so the lazy-link dialog
    can suggest candidate folders by name (title_candidates);
    like ?img= it is display/suggestion data only for the
    app, never a path and never stored. URLs without the
    parameter simply yield None."""
    return _protocol_query(url, "title")


def protocol_url(work_id):
    """The URL the site opens for a work number."""
    return "%s://launch/%s" % (SCHEME, work_id)


# ---------------------------------------------------------------- registration
#
# The nukiroku:// protocol registration lives under HKCU
# (Software\Classes\nukiroku, current user only, no admin
# rights). The registry READS AND WRITES are the shell's job
# (nukiroku_launcher.py, winreg); the strings and the policy
# decisions are pure logic here so they stay unit-testable on
# any OS.

def protocol_open_command(exe_path):
    """The shell\\open\\command value that makes Windows run
    exe_path for a nukiroku:// URL: the quoted exe path plus
    the quoted URL placeholder. This is exactly what
    register_protocol.bat writes."""
    return '"%s" "%%1"' % exe_path


def parse_open_command_exe(command):
    """Exe path out of a registered shell\\open\\command value,
    or None when nothing usable is in there. Handles the
    quoted form this app writes ('"C:\\a b\\app.exe" "%1"')
    and a bare unquoted path with a trailing %1 argument."""
    if not command:
        return None
    s = str(command).strip()
    if not s:
        return None
    if s.startswith('"'):
        end = s.find('"', 1)
        if end <= 1:
            return None
        return s[1:end]
    for suffix in (' "%1"', " %1", '"%1"', "%1"):
        if s.endswith(suffix):
            s = s[: -len(suffix)].rstrip()
            break
    return s or None


def _norm_reg_path(path):
    """A registry path reduced for comparison: separators
    unified, case folded (Windows paths are case-insensitive).
    Deliberately string-based (not os.path) so the comparison
    means the same on every OS the tests run on."""
    return str(path).replace("/", "\\").rstrip("\\").casefold()


def registration_status(registered_exe, current_exe, exists=None):
    """Classify the protocol registration against the exe that
    is running now:
      "unregistered" — nothing is registered.
      "current"      — the registration points at this exe.
      "dangling"     — it points at an exe that no longer
                       exists (moved away or rebuilt elsewhere).
      "other"        — it points at another exe that still
                       exists (a second copy of the launcher).
    `exists` is injectable for tests; the default is
    os.path.isfile."""
    if exists is None:
        exists = os.path.isfile
    if not registered_exe:
        return "unregistered"
    if _norm_reg_path(registered_exe) == _norm_reg_path(current_exe):
        return "current"
    if not exists(registered_exe):
        return "dangling"
    return "other"


def registration_action(status):
    """What opening the admin window does with a registration
    of the given status: "register" points it at the running
    exe, "none" leaves it alone. Only "unregistered" and
    "dangling" register automatically — in both cases nothing
    live can be using the registration. A registration owned
    by another exe that still exists is NEVER taken over
    silently (the same rule as the link table: a live entry
    is never re-pointed without the user's hand); the admin
    window shows it and the user switches deliberately with
    the re-register button."""
    return "register" if status in ("unregistered", "dangling") else "none"


# ---------------------------------------------------------------- store

def default_data_dir(env=None):
    """Where links.json lives. DATA_ENV wins (development/tests);
    otherwise %LOCALAPPDATA% — data stays off cloud-synced folders
    and survives exe rebuilds (PLAY LOG's storage rule)."""
    env = os.environ if env is None else env
    override = env.get(DATA_ENV)
    if override:
        return override
    base = env.get("LOCALAPPDATA")
    if base:
        return os.path.join(base, APP_DIR_NAME)
    xdg = env.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(xdg, APP_DIR_NAME)


class LinkStore:
    """links.json: {"version":1, "roots":[...],
    "links": {RJ…: {"path": folder, "launch": exe-or-absent,
    "added": iso-date}},
    "last_scan": {"unmatched": n, "archives": n, "at": stamp}
    or absent}. last_scan is the most recent rescan's counts,
    kept so the admin window can always show how many folders
    still have no work number — the rescan dialog alone left
    users thinking those works were unusable once it closed
    (Posaki, 2026-12-10)."""

    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.file = os.path.join(data_dir, "links.json")
        self.data = {"version": 1, "roots": [], "links": {},
                     "last_scan": None}
        # Set by load() when links.json itself could not be read:
        # a human-readable note saying the table came from a
        # backup, or had to start empty. The shell surfaces it so
        # a silent recovery never surprises the user.
        self.recovery_note = None

    @staticmethod
    def _parse(raw):
        if not isinstance(raw, dict):
            raise ValueError("links file is not an object")
        roots = raw.get("roots") or []
        links = raw.get("links") or {}
        if not isinstance(roots, list) or not isinstance(links, dict):
            raise ValueError("links file has an unexpected shape")
        return list(roots), dict(links), LinkStore._parse_last_scan(
            raw.get("last_scan"))

    @staticmethod
    def _parse_last_scan(value):
        """A stored last_scan, or None when absent or malformed.
        A bad value must never make the whole table unreadable:
        the counts are display state, not link data."""
        if not isinstance(value, dict):
            return None
        try:
            unmatched = int(value["unmatched"])
            archives = int(value.get("archives") or 0)
        except (KeyError, TypeError, ValueError):
            return None
        if unmatched < 0 or archives < 0:
            return None
        at = value.get("at")
        return {"unmatched": unmatched, "archives": archives,
                "at": at if isinstance(at, str) else ""}

    def _read_file(self, path):
        with open(path, "r", encoding="utf-8") as fh:
            return self._parse(json.load(fh))

    def _backup_files(self):
        """Backup copies of links.json, newest first (the folder
        names are timestamps, so name order is time order)."""
        root = os.path.join(self.data_dir, "backups")
        if not os.path.isdir(root):
            return []
        out = []
        for name in sorted(os.listdir(root), reverse=True):
            cand = os.path.join(root, name, "links.json")
            if os.path.isfile(cand):
                out.append(cand)
        return out

    def load(self):
        """Read links.json. A damaged file must never stop the
        app from starting: fall back to the newest backup that
        still parses (and restore it as links.json), or to an
        empty table when nothing usable is left. Either way the
        recovery is reported through self.recovery_note."""
        if os.path.isfile(self.file):
            try:
                roots, links, last = self._read_file(self.file)
                self.data["roots"], self.data["links"] = roots, links
                self.data["last_scan"] = last
                return self.data
            except (OSError, ValueError):
                pass  # damaged: try the backups below
            for cand in self._backup_files():
                try:
                    roots, links, last = self._read_file(cand)
                except (OSError, ValueError):
                    continue  # this backup is damaged too; older one
                self.data["roots"], self.data["links"] = roots, links
                self.data["last_scan"] = last
                try:
                    shutil.copy2(cand, self.file)
                except OSError:
                    pass  # data is loaded; the next save rewrites it
                stamp = os.path.basename(os.path.dirname(cand))
                self.recovery_note = (
                    "作品の登録データ（links.json）が壊れていたため、"
                    "バックアップ（%s）から復旧しました。"
                    "登録内容はバックアップ時点の状態に戻っています。"
                    "足りない作品があれば、管理画面の「再読み込み」で"
                    "追加できます。" % stamp)
                return self.data
            self.recovery_note = (
                "作品の登録データ（links.json）が壊れていて、使える"
                "バックアップも無かったため、登録が空の状態で起動しました。"
                "管理画面で保存先フォルダを登録し直して、「再読み込み」を"
                "押してください。")
        return self.data

    def save(self):
        os.makedirs(self.data_dir, exist_ok=True)
        if os.path.isfile(self.file):
            self._backup()
        tmp = self.file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, self.file)

    def record_scan(self, stats):
        """Remember a rescan's counts for the admin window's
        always-visible status. Display state only: it never
        influences linking or launching."""
        self.data["last_scan"] = {
            "unmatched": int(stats.get("unmatched") or 0),
            "archives": int(stats.get("archives") or 0),
            "at": time.strftime("%Y-%m-%d %H:%M"),
        }

    def _backup(self, keep=5):
        bdir = os.path.join(self.data_dir, "backups", time.strftime("%Y%m%d_%H%M%S"))
        os.makedirs(bdir, exist_ok=True)
        shutil.copy2(self.file, os.path.join(bdir, "links.json"))
        root = os.path.join(self.data_dir, "backups")
        names = sorted(os.listdir(root))
        for old in names[:-keep] if keep > 0 else names:
            shutil.rmtree(os.path.join(root, old), ignore_errors=True)

    # -- link table -------------------------------------------------
    def link(self, work_id, folder, launch=None):
        entry = {"path": folder, "added": time.strftime("%Y-%m-%d")}
        if launch:
            entry["launch"] = launch
        self.data["links"][work_id] = entry

    def unlink(self, work_id):
        self.data["links"].pop(work_id, None)

    def set_launch(self, work_id, launch):
        """Hand-pick the launch file for a linked work (stored as
        the entry's "launch", which find_launch honours over the
        auto choice). Returns False when the work is not linked."""
        entry = self.data["links"].get(work_id)
        if entry is None:
            return False
        entry["launch"] = launch
        return True

    def clear_launch(self, work_id):
        """Drop the hand-picked launch file, back to the auto
        choice. Returns False when the work is not linked."""
        entry = self.data["links"].get(work_id)
        if entry is None:
            return False
        entry.pop("launch", None)
        return True

    def relink(self, work_id, new_folder):
        """Point a linked work at a different folder (the user
        moved the work, or is re-picking its folder by hand).
        A hand-picked launch file follows when the same
        relative file exists in the new folder, and is dropped
        (back to the auto choice) when it does not — the pick
        must never be left pointing into the old location.
        Returns False when the work is not linked, else how
        the launch pick was handled: "kept" / "cleared" /
        "none" (there was no pick)."""
        entry = self.data["links"].get(work_id)
        if entry is None:
            return False
        outcome = "none"
        if entry.get("launch"):
            rebased = rebase_launch(entry, new_folder)
            if rebased:
                entry["launch"] = rebased
                outcome = "kept"
            else:
                entry.pop("launch", None)
                outcome = "cleared"
        entry["path"] = new_folder
        return outcome

    def get(self, work_id):
        return self.data["links"].get(work_id)


# ---------------------------------------------------------------- scan

def _dir_has_launchable(dirpath, names):
    low = [n.lower() for n in names]
    return any(n.endswith(".exe") or os.path.splitext(n)[1] in ARCHIVE_EXTS for n in low)


def scan_roots(roots, max_dirs=None):
    """Walk the registered roots and auto-link folders whose name
    carries a work number.

    Returns (links, stats):
      links — {work_id: folder} in deterministic order: roots in
        registration order, entries sorted inside each level, so
        the same library always yields the same table.
      stats — {"dirs_seen", "matched", "unmatched", "archives",
        "duplicates": [(work_id, first_folder, other_folder)],
        "truncated"}
        A work number claimed by TWO OR MORE folders is never
        auto-linked: picking one silently could point the work
        at the wrong game (hardening, Posaki 2026-12-10), so
        every claimant stays unlinked and each extra folder is
        reported in "duplicates" for the admin window to show.
        "unmatched" counts folders that hold game-like content
        (an .exe or an archive directly inside) but no work
        number in their name — those are the works a user can
        still link by hand at first launch.
        "truncated" is True when the walk stopped early because
        the number of visited folders reached max_dirs (default
        MAX_SCAN_DIRS): some works may then be missing from the
        table, so the shell must say so — a capped scan never
        drops works silently.
    """
    if max_dirs is None:
        max_dirs = MAX_SCAN_DIRS
    links = {}
    first_claim = {}  # work_id -> first folder that claimed it
    dup_ids = set()   # work_ids claimed by 2+ folders: never linked
    stats = {"dirs_seen": 0, "matched": 0, "unmatched": 0,
             "archives": 0, "duplicates": [], "truncated": False}
    counted = []  # path prefixes already claimed (matched/unmatched)

    def claimed(path):
        return any(path == p or path.startswith(p + os.sep) for p in counted)

    stop = False
    for root in roots:
        if stop:
            break
        if not root or not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            if stats["dirs_seen"] >= max_dirs:
                stats["truncated"] = True
                stop = True
                break
            rel = os.path.relpath(dirpath, root)
            depth = 0 if rel == "." else rel.count(os.sep) + 1
            dirnames.sort()
            stats["dirs_seen"] += 1
            wid = extract_work_id(os.path.basename(dirpath)) if depth > 0 else None
            if wid:
                if wid in dup_ids:
                    stats["duplicates"].append(
                        (wid, first_claim[wid], dirpath))
                elif wid in links:
                    # A second claimant: un-link the work rather
                    # than guess which folder is the right game.
                    first_claim[wid] = links.pop(wid)
                    dup_ids.add(wid)
                    stats["duplicates"].append(
                        (wid, first_claim[wid], dirpath))
                else:
                    links[wid] = dirpath
                counted.append(dirpath)
                dirnames[:] = []  # a work folder: do not descend
                continue
            for name in filenames:
                if os.path.splitext(name)[1].lower() in ARCHIVE_EXTS \
                        and extract_work_id(name):
                    stats["archives"] += 1  # packed work: nothing to launch yet
            if depth > 0 and not claimed(dirpath) \
                    and _dir_has_launchable(dirpath, filenames):
                stats["unmatched"] += 1
                counted.append(dirpath)
            if depth >= MAX_SCAN_DEPTH:
                dirnames[:] = []
    stats["matched"] = len(links)
    return links, stats


# ---------------------------------------------------------------- title candidates

def _normalize_title(text):
    """A title (or folder name) reduced to the characters that
    identify it: NFKC-normalised, lower-cased, and stripped of
    everything that is not a letter or a digit — spaces, full-
    width spaces, brackets, ☆ and other decoration that folder
    names add around a title or drop from it wash out, so the
    comparison is about the title's characters themselves.
    Japanese characters are letters for this purpose and stay."""
    if not text:
        return ""
    folded = unicodedata.normalize("NFKC", str(text)).lower()
    return "".join(ch for ch in folded if ch.isalnum())


def _common_substring_len(a, b):
    """Length of the longest contiguous run of characters the
    two strings share."""
    if len(a) > len(b):
        a, b = b, a
    best = 0
    prev = [0] * (len(a) + 1)
    for j in range(1, len(b) + 1):
        cur = [0] * (len(a) + 1)
        for i in range(1, len(a) + 1):
            if a[i - 1] == b[j - 1]:
                cur[i] = prev[i - 1] + 1
                if cur[i] > best:
                    best = cur[i]
        prev = cur
    return best


def _title_match(ntitle, nfolder):
    """How strongly a normalised folder name matches a
    normalised title: (tier, matched) or None. Tier 3 — the
    whole title sits in the name. Tier 2 — a leading part of
    the title (4 or more characters) sits in the name. Tier 1
    — a shared run of 6 or more characters that also covers
    at least half the title. `matched` is the length of the
    run that earned the tier, for ranking inside a tier."""
    if ntitle in nfolder:
        return (3, len(ntitle))
    for cut in range(len(ntitle) - 1, 3, -1):
        if ntitle[:cut] in nfolder:
            return (2, cut)
    shared = _common_substring_len(ntitle, nfolder)
    if shared >= 6 and shared * 2 >= len(ntitle):
        return (1, shared)
    return None


def title_candidates(roots, title, links=None, max_dirs=None):
    """Candidate folders for a work whose folder carries no
    work number, ranked by how strongly each folder's NAME
    matches the work's title. Returns up to 5 absolute paths.

    This only ever SUGGESTS: nothing is linked here, and the
    caller (the lazy-link dialog) lets the user pick — a wrong
    guess must never silently attach a work to the wrong game
    (Posaki's hard rule, 2026-12-10).

    Matching: title and folder names are both normalised
    (_normalize_title) and scored by _title_match. A
    normalised title shorter than 4 characters yields no
    candidates at all — too little to go on.

    Excluded: folders the link table already points at (they
    belong to another work), and folders whose name carries a
    work number (the number scan's territory). Neither kind is
    descended into, exactly as scan_roots treats a work
    folder. The walk mirrors scan_roots: roots in registration
    order, entries sorted inside each level, MAX_SCAN_DEPTH
    deep, MAX_SCAN_DIRS folders at most — so the result is
    deterministic, and ties inside a tier keep walk order."""
    ntitle = _normalize_title(title)
    if len(ntitle) < 4:
        return []
    if max_dirs is None:
        max_dirs = MAX_SCAN_DIRS
    taken = set()
    for entry in (links or {}).values():
        path = (entry or {}).get("path")
        if path:
            taken.add(os.path.normpath(path))
    scored = []  # (tier, matched, walk order, path)
    seen = 0
    order = 0
    stop = False
    for root in roots:
        if stop:
            break
        if not root or not os.path.isdir(root):
            continue
        for dirpath, dirnames, _filenames in os.walk(root):
            if seen >= max_dirs:
                stop = True
                break
            rel = os.path.relpath(dirpath, root)
            depth = 0 if rel == "." else rel.count(os.sep) + 1
            dirnames.sort()
            seen += 1
            if depth > 0:
                base = os.path.basename(dirpath)
                if extract_work_id(base) is not None \
                        or os.path.normpath(dirpath) in taken:
                    dirnames[:] = []  # another work's folder: hands off
                    continue
                match = _title_match(ntitle, _normalize_title(base))
                if match:
                    scored.append((match[0], match[1], order, dirpath))
                    order += 1
                    dirnames[:] = []  # the work folder itself: don't descend
                    continue
            if depth >= MAX_SCAN_DEPTH:
                dirnames[:] = []
    scored.sort(key=lambda item: (-item[0], -item[1], item[2]))
    return [path for _tier, _matched, _order, path in scored[:5]]


# ---------------------------------------------------------------- launch

def pe_machine(path):
    """PE machine type: 0x8664 (x64) / 0x14c (x86) / None when the
    file is not a readable PE. Read by hand, like PLAY LOG."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(64)
            if len(head) < 64 or head[:2] != b"MZ":
                return None
            (offset,) = struct.unpack_from("<I", head, 0x3C)
            fh.seek(offset)
            sig = fh.read(6)
            if len(sig) < 6 or sig[:4] != b"PE\0\0":
                return None
            return struct.unpack_from("<H", sig, 4)[0]
    except (OSError, struct.error):
        return None


def bitness_label(path):
    """Bitness of a file as a display label: "64bit" / "32bit" /
    "不明". Judged from the PE machine type (pe_machine); a file
    that is not a readable PE, or whose machine is neither of the
    two known values, is "不明"."""
    machine = pe_machine(path)
    if machine == 0x8664:
        return "64bit"
    if machine == 0x14C:
        return "32bit"
    return "不明"


def _exe_rank(folder, path, depth):
    name = os.path.basename(path)
    low = name.lower()
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    unity = os.path.isdir(os.path.join(
        os.path.dirname(path), os.path.splitext(name)[0] + "_Data"))
    known = KNOWN_LAUNCHER_NAMES.index(low) if low in KNOWN_LAUNCHER_NAMES else 99
    # Lower sorts first: shallowest, then 64-bit, then a Unity
    # marker, then a known launcher name, then the biggest file.
    return (depth, pe_machine(path) != 0x8664, not unity, known, -size)


def _launch_files(folder):
    """Walk a work folder and collect (exes, htmls): exes are
    (depth, path) for every .exe that is not an excluded helper,
    htmls are (depth, path) for the HTML candidates, both within
    MAX_EXE_DEPTH. Shared by find_launch and launch_candidates so
    the manual picker always offers exactly the files the auto
    choice considers — same range, same exclusions."""
    exes = []
    htmls = []
    for dirpath, dirnames, filenames in os.walk(folder):
        rel = os.path.relpath(dirpath, folder)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        if depth > MAX_EXE_DEPTH:
            dirnames[:] = []
            continue
        dirnames.sort()
        for name in filenames:
            low = name.lower()
            if low.endswith(".exe"):
                if any(word in low for word in EXE_EXCLUDE_WORDS):
                    continue
                exes.append((depth, os.path.join(dirpath, name)))
            elif low in HTML_CANDIDATES:
                htmls.append((depth, os.path.join(dirpath, name)))
    return exes, htmls


def rebase_launch(entry, new_folder):
    """Where an entry's hand-picked launch file lives after
    its folder moved to new_folder: the same relative path
    inside the new folder when that file exists there, else
    None (the pick does not follow — caller drops it, back to
    the auto choice). A pick outside the old folder (a
    hand-edited links.json) never follows."""
    entry = entry or {}
    launch = entry.get("launch")
    old = entry.get("path")
    if not launch or not old:
        return None
    rel = os.path.relpath(launch, old)
    if rel.startswith(".." + os.sep) or rel == "..":
        return None
    cand = os.path.join(new_folder, rel)
    return cand if os.path.isfile(cand) else None


def find_launch(folder, manual=None):
    """Decide what to start for a work folder.

    Returns (kind, path): kind is "exe", "html" or "none".
    A hand-picked launch file (manual) wins when it still exists.
    """
    if manual and os.path.isfile(manual):
        return ("exe", manual)
    if not folder or not os.path.isdir(folder):
        return ("none", None)
    exes, htmls = _launch_files(folder)
    if exes:
        exes.sort(key=lambda item: _exe_rank(folder, item[1], item[0]))
        return ("exe", exes[0][1])
    if htmls:
        htmls.sort()
        return ("html", htmls[0][1])
    return ("none", None)


def launch_candidates(folder):
    """Every launchable .exe in a work folder, best first: the
    order is find_launch's ranking, so item [0] is what the auto
    choice would start. Each item is {"path", "rel", "bits"} —
    the absolute path, the path relative to the work folder
    (for display), and the bitness label. Even a single
    candidate is returned, so the user can see and confirm what
    would start; an empty list means no candidate at all."""
    if not folder or not os.path.isdir(folder):
        return []
    exes, _htmls = _launch_files(folder)
    exes.sort(key=lambda item: _exe_rank(folder, item[1], item[0]))
    return [{"path": path,
             "rel": os.path.relpath(path, folder),
             "bits": bitness_label(path)}
            for _depth, path in exes]


def launch_summary(entry):
    """What a link entry would start, for display in the admin
    window: {"kind", "path", "name", "bits", "manual"}.
    kind/path mirror find_launch; name is the target's file
    name; bits is the bitness label when the target is an exe
    (None otherwise); manual is True only when a hand-picked
    launch file is the one actually in effect (a stale pick
    whose file is gone falls back to the auto choice and
    reports manual=False)."""
    entry = entry or {}
    manual = entry.get("launch")
    kind, path = find_launch(entry.get("path"), manual)
    return {"kind": kind,
            "path": path,
            "name": os.path.basename(path) if path else None,
            "bits": bitness_label(path) if kind == "exe" else None,
            "manual": bool(manual) and kind == "exe" and path == manual}


def perform_launch(kind, path, spawn=None, open_file=None):
    """Start the target. spawn/open_file are injectable for tests;
    the defaults do the real Windows thing: an exe runs with its
    own folder as cwd, anything else goes to the OS default app.
    Returns True when something was started."""
    if kind == "none" or not path:
        return False
    if kind == "exe":
        if spawn is None:
            import subprocess

            def spawn(argv, cwd):
                subprocess.Popen(argv, cwd=cwd)
        spawn([path], os.path.dirname(path))
        return True
    if open_file is None:
        def open_file(target):
            if hasattr(os, "startfile"):
                os.startfile(target)  # Windows only
            else:
                import webbrowser
                webbrowser.open("file://" + target)
    open_file(path)
    return True


def open_folder(path, open_file=None):
    """Fallback when no launch target can be decided: show the
    folder itself."""
    if not path or not os.path.isdir(path):
        return False
    if open_file is None:
        def open_file(target):
            if hasattr(os, "startfile"):
                os.startfile(target)
            else:
                import webbrowser
                webbrowser.open("file://" + target)
    open_file(path)
    return True
