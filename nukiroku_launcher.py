"""nukiroku_launcher.py — Nukiroku PC-link launcher (experimental).

Entry point of the companion app. Two ways in:

  NukirokuLauncher.exe nukiroku://launch/RJ123456
      Invoked by Windows through the protocol registration. Looks
      the work number up in the local link table and starts the
      work. An unlinked number asks for its folder once (lazy
      linking) and then starts it.

  NukirokuLauncher.exe            (no argument)
      Opens the small admin window: register download folders,
      rescan, review or remove links. Opening the window also
      looks after the nukiroku:// registration (see
      ensure_registration): the user never has to run a
      separate registration script.

  NukirokuLauncher.exe --scan     prints the scan result as JSON
  NukirokuLauncher.exe --selftest runs the core asserts and exits

tkinter is imported lazily inside the functions that need it, so
the protocol path with a known link never touches the GUI stack,
and this module stays importable on machines without tkinter.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import launcher_core as core


def load_store():
    store = core.LinkStore(core.default_data_dir())
    store.load()
    if store.recovery_note:
        # links.json was damaged and the table was recovered (or
        # restarted empty). Say so on stderr — stdout stays clean
        # for --scan's JSON — and admin_window shows it too.
        print(store.recovery_note, file=sys.stderr)
    return store


def rescan(store):
    """Add auto-links for works that are not linked yet.

    Existing links — hand-made or auto — are NEVER moved by a
    rescan while their folder still exists: a linked work
    keeps pointing at its folder (and its hand-picked launch
    file) until the user changes it, so no update or rescan
    can silently re-point a work at a different game (Posaki's
    hard rule, 2026-12-10). Works the scan reports as
    duplicates are not in `found` at all, so they stay
    unlinked here too.

    The single exception (Posaki, 2026-12-10): a link whose
    folder is GONE is treated as a moved work. When exactly
    one folder now claims the number, the link follows it
    (store.relink, so a hand-picked launch file follows or is
    dropped the same way as a manual re-pick) and the move is
    recorded in stats["moved"]. When several folders claim
    the number, nothing is re-pointed and the work is
    recorded in stats["unresolved"] for the dialog to show.

    stats also gains "newly" (work ids linked by THIS run)
    and "total" (links in the table afterwards), which the
    completion dialog reports via rescan_message."""
    found, stats = core.scan_roots(store.data["roots"])
    stats["moved"] = []
    stats["unresolved"] = []
    stats["newly"] = []
    for wid, folder in found.items():
        old = store.data["links"].get(wid)
        if old is None:
            store.link(wid, folder)
            stats["newly"].append(wid)
        elif not os.path.isdir(old.get("path") or ""):
            old_path = old.get("path")
            store.relink(wid, folder)
            stats["moved"].append((wid, old_path, folder))
    dup_ids = {d[0] for d in stats["duplicates"]}
    for wid, entry in store.data["links"].items():
        if wid in dup_ids and not os.path.isdir(entry.get("path") or ""):
            stats["unresolved"].append((wid, entry.get("path")))
    store.record_scan(stats)
    store.save()
    stats["total"] = len(store.data["links"])
    return stats


def _id_list(ids, limit=5):
    """Work ids as one display line: sorted, de-duplicated,
    capped at `limit` entries with a trailing 、ほか○件 so a
    long list never floods the dialog."""
    ids = sorted(set(ids))
    text = "、".join(ids[:limit])
    rest = len(ids) - limit
    if rest > 0:
        text += "、ほか%d件" % rest
    return text



# 常時表示の状態と案内（管理ウィンドウ）。番号なしフォルダの
# 件数と登録方法は再読み込みダイアログにしか無く、閉じた利用者が
# 「残りは使えない」と思い込んだ（ポサキ指摘 2026-12-10）。
# 件数（最後の再読み込み時点）と登録方法を管理ウィンドウに
# 常時出し、次に押すボタンを1つだけ強調する。
ADMIN_HINT = (
    "フォルダ名に作品番号が無い作品は、サイトのタイルの再生"
    "ボタンを押してフォルダを選ぶと登録でき、次からはそのまま"
    "起動できます。")

# 「サイトを開く」の行き先。PC連携は実験サイトのみ
# （本番には入れない、ポサキ明言 2026-12-10）。
SITE_URL = "https://dlsite-tier-list-launcher.pages.dev/used"

PARENT_FOLDER_NOTE = (
    "作品フォルダが入っている親フォルダを選んでください。"
    "例：D:\\同人ゲーム の中に各作品のフォルダがある場合は、"
    "D:\\同人ゲーム を選びます。")

CLOSE_NOTE = "この管理画面を閉じても、サイトの再生ボタンから起動できます。"


def status_text(store):
    """Always-visible status for the admin window: how many
    works launch right away, how many folders still have no
    work number (as of the last rescan), and how those get
    registered. Before any rescan the numberless count is
    unknown and says so instead of guessing."""
    lines = ["すぐ起動できる作品：%d件" % len(store.data["links"])]
    last = store.data.get("last_scan")
    if last is not None:
        lines.append("番号が無いフォルダ：%d件（最後の再読み込み時点）"
                     % last["unmatched"])
        if last["unmatched"]:
            lines.append(ADMIN_HINT)
    elif store.data["roots"]:
        lines.append("番号が無いフォルダの数は、「再読み込み」を"
                     "押すと分かります。")
    return "\n".join(lines)


def next_step(store, scan_dirty=False):
    """Which button the admin window should emphasise, and the
    one-line guidance above it: (button_key, text) with
    button_key in "add" / "rescan" / "site". scan_dirty means
    a root was added or removed since the last rescan, so the
    counts on screen no longer cover the registered folders."""
    if not store.data["roots"]:
        return ("add", "次は「フォルダを追加」で、作品が入っている"
                       "親フォルダを登録してください。")
    if scan_dirty or store.data.get("last_scan") is None:
        return ("rescan", "次は「再読み込み」を押してください。")
    return ("site", "次はサイトで再生ボタンを表示して、タイルの"
                    "再生ボタンを押してください。")

def rescan_message(stats):
    """The 再読み込み完了 dialog text: what happened, in plain
    words, and what the user can do next — never a bare row
    of counts. A bare count list ("自動で対応付け：3件／…")
    left the user not knowing what the numbers meant or what
    to do with them (Posaki, 2026-12-10), so each section
    states its result and the next action, and a section with
    nothing to report is left out entirely."""
    lines = []
    newly = stats.get("newly") or []
    if newly:
        lines.append("新しく %d 件の作品を登録しました：%s"
                     % (len(newly), _id_list(newly)))
        lines.append("→ サイトのタイルの再生ボタンを押すと、"
                     "そのまま起動できます。")
    else:
        lines.append("新しく登録された作品はありませんでした。")
    if stats.get("total") is not None:
        lines.append("登録されている作品は合計 %d 件です。" % stats["total"])
    if stats.get("moved"):
        lines.append("")
        lines.append("フォルダの移動に合わせて、保存先を新しい場所へ"
                     "付け替えました：%s"
                     % _id_list([m[0] for m in stats["moved"]]))
        lines.append("→ そのまま再生ボタンから起動できます。")
    if stats.get("unresolved"):
        lines.append("")
        lines.append("保存先フォルダが無くなった作品があります：%s"
                     % _id_list([u[0] for u in stats["unresolved"]]))
        lines.append("新しい候補のフォルダが複数あって、"
                     "自動では付け替えませんでした。")
        lines.append("→ 下の一覧で作品を選び、「フォルダを選び直す」"
                     "ボタンで新しいフォルダを指定してください。")
    if stats.get("duplicates"):
        lines.append("")
        lines.append("同じ作品番号のフォルダが複数見つかった作品が"
                     "あります：%s"
                     % _id_list([d[0] for d in stats["duplicates"]]))
        lines.append("間違ったゲームに結び付けないよう、"
                     "登録せずに残しました。")
        lines.append("→ その作品は、サイトで再生ボタンを押したときに"
                     "フォルダを選んで登録できます。")
    if stats.get("unmatched"):
        lines.append("")
        lines.append("作品番号が分からなかったフォルダ：%d 件"
                     % stats["unmatched"])
        lines.append("ゲームのフォルダは見つかりましたが、フォルダ名に"
                     "作品番号（RJ123456 のような番号）が入っていないため、"
                     "どの作品か自動では分かりませんでした。")
        lines.append("→ こういう作品は、サイトでその作品の再生ボタンを"
                     "押してください。サムネイルとタイトル候補を見ながら"
                     "フォルダを選んで登録できます。一度登録すれば、"
                     "次からはそのまま起動できます。")
    if stats.get("archives"):
        lines.append("")
        lines.append("圧縮ファイルのままの作品：%d 件" % stats["archives"])
        lines.append("zip などの圧縮ファイルのままでは起動できません。")
        lines.append("→ 先に解凍してフォルダにしてから、もう一度"
                     "「再読み込み」を押してください。")
    if stats.get("truncated"):
        lines.append("")
        lines.append("フォルダの数が上限（%s 件）に達したため、"
                     "途中で探すのをやめました。"
                     % format(core.MAX_SCAN_DIRS, ","))
        lines.append("まだ見つかっていない作品があるかもしれません。")
        lines.append("→ 保存先フォルダを分けて登録すると、残りも探せます。")
    return "\n".join(lines)


def launch_work(work_id, store, ask_folder=None):
    """Start a work by number. Returns one of:
    "launched" / "opened-folder" / "cancelled" / "not-found".
    ask_folder(work_id) -> folder-or-None supplies the lazy link
    dialog (GUI in production, a stub in tests)."""
    entry = store.get(work_id)
    if entry is None:
        if ask_folder is None:
            return "not-found"
        folder = ask_folder(work_id)
        if not folder:
            return "cancelled"
        store.link(work_id, folder, )
        store.data["links"][work_id]["manual"] = True
        store.save()
        entry = store.get(work_id)
    kind, target = core.find_launch(entry["path"], entry.get("launch"))
    if kind == "none":
        return "opened-folder" if core.open_folder(entry["path"]) else "not-found"
    core.perform_launch(kind, target)
    return "launched"


# ---------------------------------------------------------------- registration
#
# The app registers the nukiroku:// protocol itself, so setup
# is just "run the exe". The registration is the same four
# HKCU values register_protocol.bat writes (that script stays
# as a manual fallback). The policy — WHEN a registration may
# be written without asking — is core.registration_action;
# this section is the Windows plumbing plus the startup care.

REG_KEY_PATH = r"Software\Classes\nukiroku"  # under HKCU


def current_exe_path():
    """The exe the protocol should point at: the running exe
    itself when frozen (PyInstaller); in a source checkout,
    the NukirokuLauncher.exe a build leaves next to this file."""
    if getattr(sys, "frozen", False):
        return sys.executable
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "NukirokuLauncher.exe")


def read_registered_exe():
    """Exe the nukiroku:// registration currently points at,
    or None (not registered, unreadable, or not on Windows).
    Never raises."""
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            REG_KEY_PATH + r"\shell\open\command") as key:
            value, _kind = winreg.QueryValueEx(key, None)
    except OSError:
        return None
    return core.parse_open_command_exe(value)


def write_registration(exe_path):
    """Register nukiroku:// for exe_path under HKCU — the same
    values register_protocol.bat writes (URL Protocol marker,
    icon, open command). User scope only, no admin rights.
    Returns (True, None) or (False, reason); never raises."""
    try:
        import winreg
    except ImportError:
        return False, "この環境ではレジストリを扱えません（Windows 専用の処理です）"
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_KEY_PATH) as key:
            winreg.SetValueEx(key, None, 0, winreg.REG_SZ,
                              "URL:Nukiroku PC Link")
            winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                              REG_KEY_PATH + r"\DefaultIcon") as key:
            winreg.SetValueEx(key, None, 0, winreg.REG_SZ, "%s,0" % exe_path)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                              REG_KEY_PATH + r"\shell\open\command") as key:
            winreg.SetValueEx(key, None, 0, winreg.REG_SZ,
                              core.protocol_open_command(exe_path))
    except OSError as exc:
        return False, str(exc)
    return True, None


def _delete_key_tree(winreg, key_path):
    """Delete an HKCU key and everything under it. Missing
    keys are fine (already unregistered)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            while True:
                try:
                    sub = winreg.EnumKey(key, 0)
                except OSError:
                    break
                _delete_key_tree(winreg, key_path + "\\" + sub)
    except OSError:
        return
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
    except OSError:
        pass


def remove_registration(delete=None):
    """Undo the nukiroku:// registration — the in-app
    replacement for unregister_protocol.bat, which is not in
    the distributed assets (first-time review, 2026-12-10).
    Returns (True, None) or (False, reason); never raises.
    Note the admin window re-registers on open
    (ensure_registration), so a full stop also needs the exe
    itself deleted; the confirm dialog says so."""
    if delete is None:
        def delete():
            import winreg
            _delete_key_tree(winreg, REG_KEY_PATH)
    try:
        delete()
    except ImportError:
        return False, "この環境ではレジストリを扱えません（Windows 専用の処理です）"
    except OSError as exc:
        return False, str(exc)
    return True, None


def ensure_registration(exe_path=None, read=None, write=None, exists=None):
    """Startup care for the registration, run when the admin
    window opens (and ONLY then — a protocol launch stays
    exactly as before, with no registration work and no extra
    dialogs). Applies core.registration_action: an absent or
    dangling registration is (re)pointed at this exe here; a
    current one is left alone; one owned by another live exe
    is left alone and merely reported. Returns a report dict
    {"status", "registered", "current", "acted", "error"} —
    "acted" is "registered" / "repaired" / None, "error" the
    failure reason when a write failed (the app never dies
    over a failed registration). read/write/exists are
    injectable for tests."""
    if exe_path is None:
        exe_path = current_exe_path()
    if read is None:
        read = read_registered_exe
    if write is None:
        write = write_registration
    registered = read()
    status = core.registration_status(registered, exe_path, exists=exists)
    report = {"status": status, "registered": registered,
              "current": exe_path, "acted": None, "error": None}
    if core.registration_action(status) == "register":
        ok, err = write(exe_path)
        if ok:
            report["acted"] = ("registered" if status == "unregistered"
                               else "repaired")
            report["status"] = "current"
            report["registered"] = exe_path
        else:
            report["error"] = err
    return report


def registration_text(report):
    """Status line for the admin window, from an
    ensure_registration report (or an equivalent fresh read).
    The wording never says プロトコル: it names what the
    registration is FOR — connecting the site's play button
    to this app — and the button to press when it needs
    fixing."""
    if report.get("error"):
        return ("サイトの再生ボタンとの連携：設定に失敗しました（%s）。\n"
                "「再登録する」ボタンでやり直せます。" % report["error"])
    status = report.get("status")
    current = report.get("current") or ""
    if status == "current":
        text = "サイトの再生ボタンとの連携：使えます（設定先：%s）" % current
        if report.get("acted") == "registered":
            text += "\nこのアプリが起動時に自動で設定しました。"
        elif report.get("acted") == "repaired":
            text += ("\n設定先のアプリが無くなっていたため、"
                     "今のアプリに設定し直しました。")
        return text
    if status == "other":
        return ("サイトの再生ボタンとの連携：別の場所にあるアプリが"
                "設定されています。\n"
                "設定先：%s\n今のアプリ：%s\n"
                "今のアプリで使いたいときは「再登録する」を押してください。"
                % (report.get("registered"), current))
    if status == "dangling":
        return ("サイトの再生ボタンとの連携：設定先のアプリが"
                "見つかりません（%s）。\n"
                "「再登録する」を押すと、今のアプリで使えるようになります。"
                % report.get("registered"))
    return ("サイトの再生ボタンとの連携：まだ設定されていません。\n"
            "「再登録する」を押すと使えるようになります。")


# ---------------------------------------------------------------- GUI

def fetch_thumbnail(url, timeout=5, limit=2_000_000):
    """Download the thumbnail the site offered in ?img=, for
    the lazy-link dialog. Any failure — no network, an HTTP
    error, an oversized body — returns None and the dialog
    simply runs without an image. Nothing is kept on disk."""
    if not url:
        return None
    try:
        import urllib.request
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "NukirokuLauncher"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read(limit + 1)
        return data[:limit] if data else None
    except Exception:
        return None


def pil_available():
    """True when Pillow (PIL) can be imported. Pillow is an
    optional dependency: with it, thumbnails can be JPEG (the
    DLsite norm); without it the app still runs and falls back
    to Tk's native image formats (PNG/GIF)."""
    try:
        import PIL.Image  # noqa: F401
        import PIL.ImageTk  # noqa: F401
        return True
    except Exception:
        return False


def pil_decode(img_bytes):
    """Decode image bytes with Pillow and return the PIL
    image (no Tk involved, so this is unit-testable headless).
    Raises on undecodable data."""
    import io

    from PIL import Image

    img = Image.open(io.BytesIO(img_bytes))
    img.load()
    return img


def tk_native_format(img_bytes):
    """'png' / 'gif' when Tk's PhotoImage can decode the data
    natively, else None. Tk (through Tcl 8.6) handles PNG and
    GIF but not JPEG."""
    if img_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if img_bytes[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    return None


def thumbnail_route(img_bytes):
    """How the lazy-link dialog will show these bytes:
    'pil' (Pillow decodes any common format, JPEG included),
    'tk' (Tk-native PNG/GIF), or None (cannot be shown — the
    dialog runs without an image)."""
    if not img_bytes:
        return None
    if pil_available():
        return "pil"
    if tk_native_format(img_bytes):
        return "tk"
    return None


def make_thumbnail_photo(img_bytes):
    """Build a Tk photo image (at most 260px on the long side)
    from downloaded thumbnail bytes. Pillow is used when
    available so JPEG works; otherwise Tk's native PNG/GIF
    decoding is the fallback. Raises when the bytes cannot be
    decoded by the available route — the caller then falls
    back to the plain dialog. Needs a Tk root to exist."""
    if pil_available():
        try:
            from PIL import ImageTk

            img = pil_decode(img_bytes)
            if img.mode not in ("RGB", "RGBA", "L"):
                img = img.convert("RGBA")
            img.thumbnail((260, 260))
            return ImageTk.PhotoImage(img)
        except Exception:
            pass  # undecodable via Pillow: try the Tk route
    import base64
    import tkinter as tk

    photo = tk.PhotoImage(data=base64.b64encode(img_bytes))
    factor = max(1, -(-max(photo.width(), photo.height()) // 260))
    if factor > 1:
        photo = photo.subsample(factor)
    return photo


def _candidate_listbox(parent, candidates):
    """The title-candidate list for the lazy-link dialogs:
    one row per candidate folder (full path, so near-identical
    names in different places stay tellable apart), the
    strongest match preselected."""
    import tkinter as tk

    box = tk.Listbox(parent, height=min(5, len(candidates)), width=80)
    for path in candidates:
        box.insert("end", path)
    if candidates:
        box.selection_set(0)
        box.see(0)
    return box


def _ask_folder_dialog(work_id, img_bytes, candidates):
    """The lazy-link dialog: the work number, its thumbnail
    when one could be shown (img_bytes None otherwise), the
    title candidates when any were found, and the plain
    folder picker. Returns the chosen folder or None.

    The candidates are suggestions only: nothing is linked
    until the user presses 「このフォルダにする」 (or picks a
    folder by hand). Raises when a supplied image cannot be
    decoded at all — the caller then retries without it."""
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    try:
        root.title("ヌキロク PC連携")
        photo = make_thumbnail_photo(img_bytes) if img_bytes else None
        if photo is not None:
            text = ("%s のフォルダがまだ登録されていません。\n"
                    "この画像の作品のフォルダを選んでください。\n"
                    "選ぶと、この作品は次からそのまま起動できるように"
                    "なります。" % work_id)
        else:
            text = ("%s のフォルダがまだ登録されていません。\n"
                    "作品のフォルダを選んでください。\n"
                    "選ぶと、この作品は次からそのまま起動できるように"
                    "なります。" % work_id)
        tk.Label(root, text=text).pack(padx=12, pady=(10, 2))
        if photo is not None:
            tk.Label(root, image=photo).pack(padx=12, pady=6)
        chosen = {"folder": None}
        box = None
        if candidates:
            tk.Label(root, text="タイトルから探した候補のフォルダ"
                                "（心当たりがあれば選んでください）").pack(
                padx=12, pady=(4, 0))
            box = _candidate_listbox(root, candidates)
            box.pack(padx=12, pady=4)

        def choose():
            folder = filedialog.askdirectory(
                title="%s のフォルダを選択" % work_id, parent=root)
            if folder:
                chosen["folder"] = folder
            root.destroy()

        def use_candidate():
            sel = box.curselection()
            if sel:
                chosen["folder"] = candidates[sel[0]]
            root.destroy()

        btns = tk.Frame(root)
        btns.pack(pady=(2, 10))
        if candidates:
            tk.Button(btns, text="このフォルダにする",
                      command=use_candidate).pack(side="left")
        tk.Button(btns, text="フォルダを選ぶ", command=choose).pack(
            side="left", padx=6)
        tk.Button(btns, text="キャンセル", command=root.destroy).pack(
            side="left")
        root.mainloop()
        return chosen["folder"]
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def _ask_folder_with_image(work_id, img_bytes, candidates=None):
    """Folder-picker dialog that shows the work's thumbnail
    (from the protocol URL's ?img=) next to its number, so the
    user links the folder while looking at the game's icon —
    plus the title candidates when any were found. The image
    is decoded by make_thumbnail_photo (Pillow when available,
    so JPEG works; Tk-native PNG/GIF otherwise). Raises when
    the image cannot be decoded at all — the caller then
    falls back to the plain dialog."""
    return _ask_folder_dialog(work_id, img_bytes, candidates)


def _ask_folder_plain(work_id, candidates):
    """Folder-picker dialog without a thumbnail (none was
    offered, or it could not be shown) but with the title
    candidates."""
    return _ask_folder_dialog(work_id, None, candidates)


def ask_folder_gui(work_id, img_url=None, candidates=None):
    import tkinter as tk
    from tkinter import filedialog, messagebox

    if img_url:
        img_bytes = fetch_thumbnail(img_url)
        if img_bytes:
            try:
                return _ask_folder_with_image(work_id, img_bytes, candidates)
            except Exception:
                pass  # undecodable image: the plain dialog below
    if candidates:
        return _ask_folder_plain(work_id, candidates)
    root = tk.Tk()
    root.withdraw()
    messagebox.showinfo(
        "ヌキロク PC連携",
        "%s のフォルダがまだ登録されていません。\n"
        "作品のフォルダを選んでください。\n"
        "選ぶと、この作品は次からそのまま起動できるようになります。" % work_id,
        parent=root)
    folder = filedialog.askdirectory(
        title="%s のフォルダを選択" % work_id, parent=root)
    root.destroy()
    return folder or None


def _launch_text(entry):
    """One-line display of a link entry's current launch target,
    e.g. ［起動: game.exe（64bit）］. A hand-picked file is
    marked 手動指定; an HTML work shows just the file name; no
    target at all says so."""
    info = core.launch_summary(entry)
    if info["kind"] == "exe":
        if info["manual"]:
            return "［起動: %s（%s・手動指定）］" % (info["name"], info["bits"])
        return "［起動: %s（%s）］" % (info["name"], info["bits"])
    if info["kind"] == "html":
        return "［起動: %s］" % info["name"]
    return "［起動ファイルなし］"


def pick_launch_gui(parent, work_id, candidates, entry):
    """Candidate picker dialog: lists the work's launchable
    .exe files (relative path + bitness), marks the auto
    choice's first pick and the target currently in effect, and
    returns the chosen absolute path — or None on cancel."""
    import tkinter as tk

    win = tk.Toplevel(parent)
    win.title("起動ファイルの選択")
    win.geometry("540x320")
    tk.Label(win, text="%s の起動ファイルを選んでください" % work_id).pack(
        anchor="w", padx=8, pady=(8, 0))
    box = tk.Listbox(win, height=10)
    box.pack(fill="both", expand=True, padx=8)
    current = core.launch_summary(entry)["path"]
    chosen = {"path": None}
    preselect = 0
    for i, cand in enumerate(candidates):
        label = "%s（%s）" % (cand["rel"], cand["bits"])
        if i == 0:
            label += " ← 自動選択の候補"
        if current == cand["path"]:
            preselect = i
            label += " ← 現在の起動対象"
        box.insert("end", label)
    box.selection_set(preselect)
    box.see(preselect)

    def ok():
        sel = box.curselection()
        if sel:
            chosen["path"] = candidates[sel[0]]["path"]
        win.destroy()

    btns = tk.Frame(win)
    btns.pack(fill="x", padx=8, pady=6)
    tk.Button(btns, text="このファイルにする", command=ok).pack(side="left")
    tk.Button(btns, text="キャンセル", command=win.destroy).pack(side="left", padx=4)
    win.transient(parent)
    win.grab_set()
    parent.wait_window(win)
    return chosen["path"]


def admin_window(store):
    import tkinter as tk
    import webbrowser
    from tkinter import filedialog, messagebox

    # Registration care happens here — when the admin window
    # opens — and nowhere else: a protocol launch never touches
    # it. A failure is reported in the status line, not raised.
    reg_report = ensure_registration()

    root = tk.Tk()
    root.title("ヌキロク PC連携（実験）")
    root.geometry("640x560")
    if store.recovery_note:
        messagebox.showwarning("ヌキロク PC連携", store.recovery_note, parent=root)

    reg_frame = tk.Frame(root)
    reg_frame.pack(fill="x", padx=8, pady=(8, 0))
    reg_var = tk.StringVar(value=registration_text(reg_report))
    tk.Label(reg_frame, textvariable=reg_var, anchor="w", justify="left",
             wraplength=500).pack(side="left", fill="x", expand=True)

    def refresh_registration():
        registered = read_registered_exe()
        current = current_exe_path()
        reg_var.set(registration_text({
            "status": core.registration_status(registered, current),
            "registered": registered, "current": current,
            "acted": None, "error": None}))

    def reregister():
        ok, err = write_registration(current_exe_path())
        if not ok:
            messagebox.showerror(
                "ヌキロク PC連携",
                "サイトの再生ボタンとの連携設定に失敗しました。\n%s"
                % (err or "理由の分からないエラーです"), parent=root)
        refresh_registration()

    def unregister():
        if not messagebox.askyesno(
                "ヌキロク PC連携",
                "サイトの再生ボタンとの連携を解除しますか？\n"
                "解除すると、再生ボタンを押しても作品は起動しなくなります。\n"
                "なお、次にこの管理画面を開くと自動で再び設定されます。"
                "完全にやめる場合は、解除後にこのアプリ（exe）を"
                "削除してください。", parent=root):
            return
        ok, err = remove_registration()
        if not ok:
            messagebox.showerror(
                "ヌキロク PC連携",
                "連携の解除に失敗しました。\n%s"
                % (err or "理由の分からないエラーです"), parent=root)
        refresh_registration()

    tk.Button(reg_frame, text="再登録する",
              command=reregister).pack(side="right")
    tk.Button(reg_frame, text="連携を解除する",
              command=unregister).pack(side="right", padx=(0, 4))

    # Always-visible status + next-step guidance. The counts
    # and the numberless-folder explanation used to live only
    # in the rescan dialog; once it closed, users could not
    # tell what state they were in or what to press next
    # (first-time review, 2026-12-10).
    status_var = tk.StringVar(value=status_text(store))
    tk.Label(root, textvariable=status_var, anchor="w", justify="left",
             wraplength=610).pack(fill="x", padx=8, pady=(8, 0))
    guide_var = tk.StringVar(value="")
    tk.Label(root, textvariable=guide_var, anchor="w", justify="left",
             wraplength=610).pack(fill="x", padx=8, pady=(4, 0))

    tk.Label(root, text="作品の保存先フォルダ").pack(anchor="w", padx=8, pady=(8, 0))
    tk.Label(root, text=PARENT_FOLDER_NOTE, anchor="w", justify="left",
             wraplength=610).pack(fill="x", padx=8)
    roots_box = tk.Listbox(root, height=4)
    roots_box.pack(fill="x", padx=8)
    for r in store.data["roots"]:
        roots_box.insert("end", r)

    link_ids = []  # work ids in links_box row order
    scan_dirty = {"value": False}  # roots changed since last rescan

    def refresh_links():
        links_box.delete(0, "end")
        del link_ids[:]
        for wid in sorted(store.data["links"]):
            e = store.data["links"][wid]
            link_ids.append(wid)
            links_box.insert(
                "end", "%s  →  %s  %s" % (wid, e["path"], _launch_text(e)))

    def selected_work():
        sel = links_box.curselection()
        if not sel or sel[0] >= len(link_ids):
            return None
        return link_ids[sel[0]]

    step_buttons = {}

    def refresh_status():
        status_var.set(status_text(store))
        key, text = next_step(store, scan_dirty["value"])
        guide_var.set(text)
        for name, btn in step_buttons.items():
            if name == key:
                btn.configure(font=("TkDefaultFont", 10, "bold"),
                              borderwidth=3)
            else:
                btn.configure(font=("TkDefaultFont", 10),
                              borderwidth=1)

    def add_root():
        folder = filedialog.askdirectory(title="保存先フォルダを選択")
        if folder and folder not in store.data["roots"]:
            store.data["roots"].append(folder)
            roots_box.insert("end", folder)
            store.save()
            scan_dirty["value"] = True
            refresh_status()

    def remove_root():
        sel = roots_box.curselection()
        if not sel:
            return
        value = roots_box.get(sel[0])
        store.data["roots"].remove(value)
        roots_box.delete(sel[0])
        store.save()
        scan_dirty["value"] = True
        refresh_status()

    def do_rescan():
        stats = rescan(store)
        scan_dirty["value"] = False
        refresh_links()
        refresh_status()
        messagebox.showinfo("再読み込み完了", rescan_message(stats))

    def open_site():
        webbrowser.open(SITE_URL)

    btns = tk.Frame(root)
    btns.pack(fill="x", padx=8, pady=4)
    step_buttons["add"] = tk.Button(btns, text="フォルダを追加",
                                    command=add_root)
    step_buttons["add"].pack(side="left")
    tk.Button(btns, text="選んだフォルダを外す", command=remove_root).pack(side="left", padx=4)
    step_buttons["rescan"] = tk.Button(btns, text="再読み込み",
                                       command=do_rescan)
    step_buttons["rescan"].pack(side="left")
    step_buttons["site"] = tk.Button(btns, text="サイトを開く",
                                     command=open_site)
    step_buttons["site"].pack(side="left", padx=4)

    tk.Label(root, text="対応付け済みの作品").pack(anchor="w", padx=8, pady=(8, 0))
    links_box = tk.Listbox(root, height=10)
    links_box.pack(fill="both", expand=True, padx=8)
    refresh_links()
    refresh_status()

    def remove_link():
        wid = selected_work()
        if not wid:
            return
        store.unlink(wid)
        store.save()
        refresh_links()
        refresh_status()

    def relink_folder():
        wid = selected_work()
        if not wid:
            messagebox.showinfo(
                "ヌキロク PC連携", "先に対応付け済みの作品を選んでください。")
            return
        folder = filedialog.askdirectory(
            title="%s の新しいフォルダを選択" % wid)
        if not folder:
            return
        outcome = store.relink(wid, folder)
        store.save()
        refresh_links()
        if outcome == "cleared":
            messagebox.showinfo(
                "ヌキロク PC連携",
                "指定していた起動ファイルは新しいフォルダに無いため、"
                "自動選択に戻しました。")

    def change_launch():
        wid = selected_work()
        if not wid:
            messagebox.showinfo(
                "ヌキロク PC連携", "先に対応付け済みの作品を選んでください。")
            return
        entry = store.get(wid)
        cands = core.launch_candidates(entry["path"])
        if not cands:
            messagebox.showinfo(
                "ヌキロク PC連携",
                "%s のフォルダには起動できる exe が見つかりませんでした。\n"
                "フォルダの中身を確認するか、「フォルダを選び直す」で"
                "別のフォルダを指定してください。" % wid)
            return
        pick = pick_launch_gui(root, wid, cands, entry)
        if pick:
            store.set_launch(wid, pick)
            store.save()
            refresh_links()

    def auto_launch():
        wid = selected_work()
        if not wid:
            messagebox.showinfo(
                "ヌキロク PC連携", "先に対応付け済みの作品を選んでください。")
            return
        if not store.get(wid).get("launch"):
            messagebox.showinfo(
                "ヌキロク PC連携", "%s はすでに自動選択です。" % wid)
            return
        store.clear_launch(wid)
        store.save()
        refresh_links()

    link_btns = tk.Frame(root)
    link_btns.pack(fill="x", padx=8, pady=6)
    tk.Button(link_btns, text="選んだ作品の対応付けを外す",
              command=remove_link).pack(side="left")
    tk.Button(link_btns, text="フォルダを選び直す",
              command=relink_folder).pack(side="left", padx=4)
    tk.Button(link_btns, text="起動ファイルを変更",
              command=change_launch).pack(side="left", padx=4)
    tk.Button(link_btns, text="自動選択に戻す",
              command=auto_launch).pack(side="left")
    tk.Label(root, text=CLOSE_NOTE, anchor="w", justify="left",
             wraplength=610).pack(fill="x", padx=8, pady=(0, 8))
    root.mainloop()

# ---------------------------------------------------------------- main

def main(argv):
    args = [a for a in argv[1:] if a]
    if "--selftest" in args:
        return _selftest()
    url = next((a for a in args if a.lower().startswith(core.SCHEME + ":")), None)
    store = load_store()
    if "--scan" in args:
        stats = rescan(store)
        print(json.dumps({"stats": stats, "links": store.data["links"]},
                         ensure_ascii=False, indent=1))
        return 0
    if url:
        work_id = core.parse_protocol_url(url)
        if not work_id:
            return 2
        img_url = core.parse_protocol_image(url)
        title = core.parse_protocol_title(url)

        def ask_folder(wid):
            # Title candidates are computed only here — when
            # the lazy-link dialog is actually needed — and
            # are only ever offered as suggestions in it; the
            # user picks. No title (older pages) means no
            # candidates and the dialog runs as before.
            cands = core.title_candidates(
                store.data["roots"], title,
                store.data["links"]) if title else []
            return ask_folder_gui(wid, img_url, cands)

        result = launch_work(work_id, store, ask_folder=ask_folder)
        return 0 if result in ("launched", "opened-folder") else 1
    if not store.data["roots"] and not store.data["links"] \
            and not store.recovery_note:
        # First run: explain, then let the user register folders.
        # (Skipped after a recovery: the admin window already
        # shows the recovery warning, and this is not a first run.)
        try:
            import tkinter as tk
            from tkinter import messagebox
            root = tk.Tk()
            root.withdraw()
            messagebox.showinfo(
                "ヌキロク PC連携（実験）",
                "このあと管理画面が開きます。\n"
                "まず「フォルダを追加」で、作品が入っている親フォルダを"
                "登録してください（複数登録できます）。\n"
                "フォルダ名に作品番号（RJ123456 のような番号）が入っている"
                "作品は、自動で登録されます。\n"
                "番号が無い作品は、サイトでその作品の再生ボタンを押した"
                "ときに、フォルダを選んで登録できます。")
            root.destroy()
        except Exception:
            pass
    admin_window(store)
    return 0


def _selftest():
    assert core.extract_work_id("[RJ01058687] x") == "RJ01058687"
    assert core.extract_work_id("vj123456") == "VJ123456"
    assert core.extract_work_id("nothing here") is None
    assert core.parse_protocol_url("nukiroku://launch/RJ123456") == "RJ123456"
    assert core.protocol_url("RJ123456") == "nukiroku://launch/RJ123456"
    print("selftest OK")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
