"""Main window: add bar, queue of video cards, defaults panel, activity log."""

import json
import os
import queue
import random
import re
import threading
import time
import tkinter as tk
import webbrowser
from collections import deque
from tkinter import filedialog, simpledialog
from .extractors import AhetxyIE

import customtkinter as ctk
import yt_dlp

from . import engine as E
from . import names as N
from . import procs
from . import selfrepair
from . import deno_loader, ytdlp_loader
from .version import VERSION
from . import theme as T
from .logins import LoginsDialog, describe as describe_logins
from .stream_dialog import StreamDialog
from .playlist import PlaylistDialog
from .subtitles import SubtitlesDialog, defaults_subtitles_label, subtitle_files
from .queue_store import PENDING, STOPPED, STOPPED_PROCESSING, QueueStore, dumps, from_dict, read_rows, to_dict
from .item import fit_site, pick_quality, trim_link
from .queue_view import EDITABLE, Item, VirtualQueue, can_embed_chapters, chapters_menu, ellipsize
from .widgets import (ChoiceDialog, Dropdown, MenuBar, PopupMenu, ThumbLoader, arrows_leave_selection, button, center_on, dark_titlebar, frozen, grab_free_while_minimized, keep_on_screen,
                      center_screen, click_anywhere, fit_screen, icon, prepare_dialog, req_height, set_window_icon, show_dialog,
                      window_centre)

APP_NAME = "YouTube Downloader"
MIN_SIZE = (980, 776)  # it opens at this size; the defaults panel needs it in audio mode
def defaults_chapters_label(s):
    """The defaults panel's Chapters button, spelled out (it has room the card's button doesn't)."""
    inside = s.chapters and can_embed_chapters(s)
    ext = E.CHAPTER_EXT.get(s.chapters_file)
    if inside and ext:
        text = f"in the file + .{ext} file"
    elif ext:
        text = f"only a .{ext} file"
    else:
        text = "in the file" if inside else "off"
    return f"Chapters: {text}  ▾"


CHAPTER_FORMAT_HELP = {
    "YouTube": "One line per chapter, 0:00 Intro, as in YouTube descriptions. Paste it anywhere.",
    "CUE": "For audio players and CD tools: each chapter becomes a track of the audio file next to it (same name, "
           "your default audio format; edit the FILE line if it differs).",
    "Matroska XML": "For MKVToolNix: add it to an MKV/WebM as its chapters.",
    "OGM": "CHAPTER01=00:00:00.000 lines: MKVToolNix, Handbrake, ffmpeg-based tools.",
    "FFmetadata": "ffmpeg's own format: ffmpeg -i video -i file -map_chapters 1 adds them to a video.",
    "WebVTT": "Chapter track for web video players (HTML <track kind=\"chapters\">).",
    "JSON": "Title, link and each chapter's start, end and title, for scripts and other programs.",
}
SETTINGS_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "YouTubeDownloader")
SETTINGS_FILE = os.path.join(SETTINGS_DIR, "settings.json")
LOADERS = 9  # threads reading video info: engine.READ_AT_ONCE for each of three sites
PAUSE = (5.0, 10.0)  # seconds between two downloads, what yt-dlp recommends for YouTube
CANCELLED = "Cancelled. Retry continues where it stopped."
CANCELLED_PROCESSING = "Cancelled while it was processed. Retry downloads it again."  # (see engine.fetch)
DEFAULT_QUALITIES = ("Best", "2160p", "1440p", "1080p", "720p", "480p", "360p")
# each has its own defaults (sites.py): YouTube, X, Instagram, TikTok, Facebook, SoundCloud, Spotify, and Other sites
DEFAULT_SITES = E.DEFAULT_SITES


def load_settings():
    """settings.json as a dict ({} when it's missing or unreadable)."""
    try:
        with open(SETTINGS_FILE, encoding="utf-8-sig") as f:  # (a file saved again by Notepad may have a BOM)
            data = json.load(f)
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def save_settings(data):
    """Written to a .tmp file first and then put in place, so closing the app (or a crash) while it writes never
    leaves a half-written settings.json, which would lose every setting."""
    try:
        os.makedirs(SETTINGS_DIR, exist_ok=True)
        tmp = SETTINGS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, SETTINGS_FILE)
    except Exception:
        pass


def settings_from(s):
    """What the window takes from settings.json, each value checked (the file may be damaged or edited by hand):
    {'site_defaults', 'defaults_site', 'outdir', 'dark', 'log_open', 'x_bird', 'preview_volume', 'logins',
    'preview_loop', 'log_height'}."""
    s = s if isinstance(s, dict) else {}

    def saved_settings(d):
        st = E.Settings.from_dict(d)
        st.audio_lang = None
        return st
    # each site in DEFAULT_SITES has its own defaults; the others start as a copy of YouTube's (which served every
    # other site before 1.0.34), SoundCloud and Spotify as Audio only
    site_defaults = {"youtube": saved_settings(s.get("defaults"))}
    saved = s.get("site_defaults") if isinstance(s.get("site_defaults"), dict) else {}
    for site in DEFAULT_SITES[1:]:
        if isinstance(saved.get(site), dict):
            st = saved_settings(saved[site])
        else:
            st = site_defaults["youtube"].copy()
            if site in ("soundcloud", "spotify"):
                st.mode = "Audio only"
        st.mode = E.fit_mode(site, st.mode)  # (posts have no chapters, SoundCloud no picture)
        site_defaults[site] = st
    outdir = s.get("outdir")
    lg = s.get("logins") if isinstance(s.get("logins"), dict) else {}

    def flag(k, default):
        return s[k] if isinstance(s.get(k), bool) else default

    def number(k, default, low, high):
        v = s.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
            return default
        return min(high, max(low, v))
    return {"site_defaults": site_defaults,
            "defaults_site": s["defaults_site"] if isinstance(s.get("defaults_site"), str)
            and s["defaults_site"] in site_defaults else "youtube",
            # (kept while it isn't there: a USB or network drive that isn't connected now is asked about when
            # downloading, not silently replaced by Downloads)
            "outdir": os.path.normpath(outdir) if isinstance(outdir, str) and outdir.strip() and os.path.isabs(outdir)
            else default_download_dir(),
            "dark": flag("dark", True), "log_open": flag("log_open", True), "x_bird": flag("x_bird", False),
            "preview_volume": float(number("preview_volume", 80, 0, 100)),
            "logins": {"browser": lg.get("browser") if lg.get("browser") in E.BROWSERS else "",
                       "file": lg.get("file") if isinstance(lg.get("file"), str) else ""},
            "preview_loop": flag("preview_loop", False),
            "log_height": number("log_height", 118, 40, 2000)}


def default_download_dir():
    d = os.path.join(os.path.expanduser("~"), "Downloads")
    return d if os.path.isdir(d) else os.path.expanduser("~")


class NameDialog(ctk.CTkToplevel):
    """Before downloading: these videos will get a different name than typed. Fix, review, or cancel."""

    SHOWN = 6

    def __init__(self, parent, items, width=620):
        super().__init__(parent, fg_color=T.BG)
        prepare_dialog(self, parent, "File names")
        self.resizable(False, False)
        self.result = None
        n = len(items)
        card = ctk.CTkFrame(self, fg_color="transparent")
        card.pack(fill="both", expand=True, padx=24, pady=(22, 18))
        ctk.CTkLabel(card, text=f"{n} video{'s' if n != 1 else ''} will be saved under a different name",
                     font=T.font(17, "bold"), text_color=T.TEXT, anchor="w").pack(fill="x")
        ctk.CTkLabel(card, text="Characters Windows doesn't allow, and names already used in the save folder or by "
                                "another video in the queue, are adjusted automatically. Or rename them yourself.",
                     font=T.font(13), text_color=T.MUTED, anchor="w", justify="left",
                     wraplength=width - 50).pack(fill="x", pady=(6, 12))
        # the buttons first, at the bottom: when the names don't fit on the screen, names go, never the buttons
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(side="bottom", fill="x", pady=(16, 0))
        button(row, "Fix and download", lambda: self._pick("fix"), kind="primary").pack(side="right", padx=(8, 0))
        button(row, "Let me rename them", lambda: self._pick("review"), kind="secondary").pack(side="right",
                                                                                             padx=(8, 0))
        button(row, "Cancel", lambda: self._pick(None), kind="ghost", width=80).pack(side="right")
        box = ctk.CTkFrame(card, fg_color=T.SURFACE, corner_radius=10, border_width=1, border_color=T.BORDER)
        box.pack(fill="x")
        rows = []
        for i, it in enumerate(items[:self.SHOWN]):
            row = ctk.CTkFrame(box, fg_color="transparent")
            row.pack(fill="x", padx=14, pady=(10 if i == 0 else 4, 0))
            rows.append(row)
            typed = f"{it.filename.strip() or '(empty)'}.{E.final_ext(it.settings)}"
            ctk.CTkLabel(row, text=ellipsize(typed, 70), font=T.font(13), text_color=T.MUTED, anchor="w").pack(
                fill="x")
            ctk.CTkLabel(row, text="→  " + ellipsize(it.final_name, 70), font=T.font(13, "bold"),
                         text_color=T.TEXT, anchor="w").pack(fill="x")
            reason = it.name_problems[0].split(";")[0]
            ctk.CTkLabel(row, text=reason, font=T.font(12), text_color=T.WARN, anchor="w", justify="left",
                         wraplength=width - 90).pack(fill="x")
        more = ctk.CTkLabel(box, text="", font=T.font(13), text_color=T.MUTED, anchor="w")

        def show_more():
            hidden = n - len(rows)
            if hidden:
                more.configure(text=f"and {hidden} more…")
                more.pack(fill="x", padx=14, pady=(6, 0))
        show_more()
        ctk.CTkFrame(box, fg_color="transparent", height=10).pack(side="bottom")
        self.protocol("WM_DELETE_WINDOW", lambda: self._pick(None))
        self.bind("<Escape>", lambda e: self._pick(None))
        # a short screen (or big text scaling) fits fewer names: drop the last ones until the dialog fits
        room = fit_screen(self, width, 100000, window_centre(parent))[1]
        while len(rows) > 1 and req_height(self) > room:
            rows.pop().destroy()
            show_more()
        center_on(self, parent, width, req_height(self))
        show_dialog(self)

    def _pick(self, value):
        self.result = value
        self.grab_release()
        self.destroy()

    @classmethod
    def ask(cls, parent, items):
        d = cls(parent, items)
        parent.wait_window(d)
        return d.result


# ---- main window -----------------------------------------------------------------
class App:
    def __init__(self, root, private=False):
        self.root = root
        self.private = private  # nothing from this window is saved: not its videos, not its settings
        arrows_leave_selection(root)
        s = settings_from(load_settings())
        self.site_defaults = s["site_defaults"]
        self.defaults_site = s["defaults_site"]
        self.outdir = s["outdir"]
        self.dark = tk.BooleanVar(value=s["dark"])
        self.log_open = tk.BooleanVar(value=s["log_open"])
        # View > Twitter bird and name for X posts: Twitter's bird on X cards, and "Twitter" in the texts, instead of X
        self.x_bird = tk.BooleanVar(value=s["x_bird"])
        E.twitter_name = self.x_bird.get()
        self.signin_warned = set()  # sites whose refused sign-in was already told in the log
        self.preview_volume = s["preview_volume"]
        E.logins.update(s["logins"])
        self.preview_loop = s["preview_loop"]
        ctk.set_appearance_mode("dark" if self.dark.get() else "light")
        # CustomTkinter hides and shows the whole window to recolour its title bar: it flickers. apply_theme does it.
        root._deactivate_windows_window_header_manipulation = True

        root.title(f"{APP_NAME} v{VERSION}" + (" (private)" if private else ""))
        root.minsize(*MIN_SIZE)
        center_screen(root, *MIN_SIZE)
        keep_on_screen(root, *MIN_SIZE)
        grab_free_while_minimized(root)
        root.configure(fg_color=T.BG)
        set_window_icon(root)

        self.items = []
        self.lock = threading.Lock()
        self.calls = queue.Queue()
        self.to_load = deque()  # videos whose info has to be read
        self.loaders = 0  # threads reading them
        self.blocked_sites = {}  # sites that stopped answering in the last run, and why (see _run_queue)
        self.run_items = set()
        self.cut_windows = {}  # id(card) -> its open Cut window
        self.thumbs = ThumbLoader(self.call_soon)
        self._header_job = None
        self._names_job = None
        self.runner = None
        self.run_ending = False  # the runner found nothing more to download and is stopping
        self.first_up = []  # cards whose Download was pressed during a run: they go before the rest
        self.cancel_flag = threading.Event()
        self.reading = 0  # playlists being read
        self.log_lines = []

        self.build_menu()
        self.build_layout()
        self._show_x_name()
        self.apply_theme()
        self.refresh_queue_header()
        self.log("info", "Ready", f"Saving to {self.short_outdir()}")
        if not os.path.isdir(self.outdir):
            self.log("warn", "The save folder isn't there now", f"{self.outdir}: it's made when downloading, or "
                                                                "asked about if its drive isn't connected")

        def sweep():  # Cut previews' leftovers in the temp folder (old copies, files of windows that were killed)
            try:
                from . import media

                media.sweep_temp()
            except Exception:
                pass
        threading.Thread(target=sweep, daemon=True, name="sweep").start()
        if private:
            self.log("info", "Private window", "its videos and settings are not kept after it's closed")
        selfrepair.on_restore = lambda n: self.call_soon(
            self.log, "warn", "App files were deleted while it was open",
            f"put back {n} file{'s' if n != 1 else ''} from the exe")
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.bind("<Control-Return>", lambda e: (self.download_all(), "break")[1])
        root.bind("<Control-d>", lambda e: (self.toggle_dark(), "break")[1])
        root.after(30, self.pump)
        self.closing = False
        self.store = QueueStore(SETTINGS_DIR, private)
        self.restore_queue()
        root.after(5000, self._autosave)

    # ---- the queue between runs ---------------------------------------------------
    def restore_queue(self):
        """Show the videos kept from last time. Those whose info is known cost no request."""
        items = self.store.load()
        if not items:
            return
        with self.lock:
            self.items.extend(items)
        unread = [it for it in items if it.info is None]
        self.log("info", f"{len(items)} video{'s' if len(items) != 1 else ''} from last time",
                 f"{len(unread)} still to load" if unread else "")
        self.queue.schedule_layout()
        self.refresh_queue_header()
        self.schedule_names()
        self._load(unread)

    def _load(self, items):
        """Read the info of these videos, a few at once (engine.read_raw spaces the reads on each site)."""
        with self.lock:
            self.to_load.extend(items)
            while self.loaders < min(LOADERS, len(self.to_load)):
                self.loaders += 1
                threading.Thread(target=self._load_work, daemon=True, name="info").start()

    def _load_work(self):
        while True:
            with self.lock:
                if self.closing or not self.to_load:
                    self.loaders -= 1
                    return
                it = self.to_load.popleft()
                if it not in self.items or it.status != "fetching":
                    continue  # removed before its turn
                ticket = E.read_ticket(it.url)  # (now, so the site's reads start in the queue's order)
            try:
                info = E.fetch_video(it.url, ticket=ticket)
            except E.MultiVideo as multi:
                self.call_soon(self._split_post, it, multi)
            except E.IsPlaylist as pl:
                self.call_soon(self._became_playlist, it, pl.url)
            except Exception as ex:
                block = E.block_reason(ex)
                self.call_soon(self._info_failed, it, E.clean_error(ex), block, E.is_transient(ex))
                if block:  # asking that site for the rest would only make it last longer; they wait for Retry
                    site = E.limit_key(it.url)
                    with self.lock:
                        rest = [r for r in self.to_load if E.limit_key(r.url) == site]
                        self.to_load = deque(r for r in self.to_load if E.limit_key(r.url) != site)
                    self.call_soon(self._not_tried, rest, block)
            else:
                self.call_soon(self._info_ready, it, info)

    def _not_tried(self, items, block):
        items = [it for it in items if it.status == "fetching"]
        for it in items:
            self._set_blocked(it, block)
        if items:
            self.log("warn", f"{len(items)} more not loaded", f"stopped asking: {block}")
            self.queue.schedule()
            self.refresh_queue_header()

    def _autosave(self):
        if not self.closing:
            try:
                # (a second window keeps its own file up to date too: a crash or shutdown mustn't lose its queue;
                # the owner of queue.json takes it in at its next start)
                self.store.save(self.items)
            finally:
                self.root.after(5000, self._autosave)

    # ---- threading helpers -------------------------------------------------------
    def call_soon(self, fn, *args):
        self.calls.put((fn, args))

    def _run_call(self, fn, args):
        """One worker-to-window call. An error in it is logged and the next calls still run (one bad call must
        not stop progress, statuses and thumbnails for good)."""
        try:
            fn(*args)
        except tk.TclError:
            pass
        except Exception as ex:
            import traceback

            traceback.print_exc()
            try:
                self.log("error", "Something went wrong in the app", f"{getattr(fn, '__name__', fn)}: {ex}")
            except Exception:
                pass

    def _drain(self):
        while True:
            try:
                fn, args = self.calls.get_nowait()
            except queue.Empty:
                return
            self._run_call(fn, args)

    def pump(self):
        # the next round is booked first: a call that opens a dialog (its own event loop) doesn't hold the rest up
        try:
            self.root.after(30, self.pump)
        except tk.TclError:
            return  # (the window is gone)
        start = time.perf_counter()
        try:
            while time.perf_counter() - start < 0.03:
                fn, args = self.calls.get_nowait()
                self._run_call(fn, args)
        except queue.Empty:
            pass

    # ---- layout --------------------------------------------------------------------
    def build_menu(self):
        busy = lambda: bool(self.runner and self.runner.is_alive())  # noqa: E731
        self.signins_entry = {"label": "", "command": self.choose_logins}  # (its label follows the X / Twitter name)
        self.menubar = MenuBar(self.root)
        self.menubar.add("File", [
            {"label": "New private window", "command": self.new_private_window, "accel": "Ctrl+Shift+N"},
            None,
            {"label": "Paste links", "command": self.paste_and_add},
            {"label": "Add stream link (m3u8)…", "command": self.add_stream},
            {"label": "Download all", "command": self.download_all, "accel": "Ctrl+Enter", "enabled": lambda: not busy()},
            {"label": "Cancel downloads", "command": self.cancel_all, "enabled": busy},
            None,
            self.signins_entry,
            None,
            {"label": "Choose save folder…", "command": self.choose_folder},
            {"label": "Open save folder", "command": self.open_folder},
            None,
            {"label": "Exit", "command": self.on_close, "accel": "Alt+F4"},
        ])
        self.menubar.add("Queue", [
            {"label": "Apply defaults to all", "command": self.apply_defaults_to_all},
            {"label": "Retry failed", "command": self.retry_failed},
            None,
            {"label": "Export queue…", "command": self.export_queue},
            {"label": "Import queue…", "command": self.import_queue},
            None,
            {"label": "Clear finished", "command": self.clear_finished},
            {"label": "Remove all", "command": self.remove_all, "enabled": lambda: not busy()},
        ])
        self.menubar.add("View", [
            {"label": "Dark mode", "checked": self.dark, "command": self.apply_theme, "accel": "Ctrl+D"},
            {"label": "Activity log", "checked": self.log_open, "command": self.apply_log_visibility},
            {"label": "Twitter bird and name for X posts", "checked": self.x_bird, "command": self.apply_x_name},
        ])
        self.menubar.add("Help", [
            {"label": "How to use", "command": self.show_guide, "accel": "F1"},
            None,
            {"label": "Update yt-dlp…", "command": self.update_ytdlp, "enabled": lambda: not busy()},
            {"label": "Download deno…", "command": self.download_deno,
             "enabled": lambda: not getattr(self, "_deno_busy", False)},
            {"label": "Open app folder", "command": lambda: os.startfile(ytdlp_loader.app_dir())},
            {"label": "Open settings folder", "command": self.open_settings_folder},
            None,
            {"label": "yt-dlp on GitHub", "command": lambda: webbrowser.open("https://github.com/yt-dlp/yt-dlp")},
            {"label": "About", "command": self.about},
        ])
        self.root.bind("<F1>", lambda e: self.show_guide())
        self.root.bind("<Control-N>", lambda e: (self.new_private_window(), "break")[1])  # Ctrl+Shift+N

    def new_private_window(self):
        try:
            ytdlp_loader.restart("--private")
        except OSError as ex:
            self.log("error", "Couldn't open a private window", str(ex))
            return
        self.log("info", "Opening a private window", "its videos and settings are not kept")

    # ---- Queue > Export / Import: the videos still to download, with their names and settings, in a file --------
    def export_queue(self):
        items = [it for it in self.items if it.status in PENDING]
        if not items:
            self.log("info", "Nothing to export", "the queue has no videos still to download")
            return
        stamp = time.strftime("%Y-%m-%d")
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Export queue", defaultextension=".json",
            initialfile=f"YouTube Downloader queue {stamp}.json", initialdir=self.outdir,
            filetypes=[("YouTube Downloader queue", "*.json"), ("All files", "*.*")])
        if not path:
            return
        data = {"app": APP_NAME, "kind": "queue", "version": 1, "app_version": VERSION,
                "exported": time.strftime("%Y-%m-%d %H:%M:%S"), "outdir": self.outdir,
                "items": [to_dict(it) for it in items]}
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(dumps(data, indent=1))
            os.replace(tmp, path)
        except (OSError, ValueError) as ex:
            self.log("error", "Couldn't export the queue", str(ex))
            return
        n = len(items)
        self.log("ok", f"Exported {n} video{'s' if n != 1 else ''}", os.path.normpath(path))

    def import_queue(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="Import queue", initialdir=self.outdir,
            filetypes=[("YouTube Downloader queue", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            data, rows = read_rows(path)
        except Exception as ex:
            self.log("error", "Couldn't import the queue", f"not a queue file: {ex}")
            return
        have = {(it.url, it.filename) for it in self.items}
        uids = {it.uid for it in self.items}
        new, skipped, bad = [], 0, 0
        for d in rows:
            try:
                it = from_dict(d, keep_stream=False)
            except Exception:
                bad += 1
                continue
            if (it.url, it.filename) in have:
                skipped += 1  # already in the queue (imported twice): the card there keeps its key and Referer
                continue
            if it.stream:
                E.set_stream(it.url, it.stream)
            if it.uid in uids:
                it.uid = Item(it.url).uid
            have.add((it.url, it.filename))
            uids.add(it.uid)
            new.append(it)
        folder = data.get("outdir") if isinstance(data.get("outdir"), str) else None
        if (new and folder and os.path.isdir(folder)
                and os.path.normcase(os.path.normpath(folder)) != os.path.normcase(self.outdir)):
            if ChoiceDialog.ask(self.root, "Save folder",
                                f"These videos were going to be saved in {folder}. Save them there?\n"
                                f"(Now: {self.outdir})",
                                [("Keep the current folder", False, "ghost"),
                                 ("Use that folder", True, "primary")], width=520):
                self.outdir = os.path.normpath(folder)
                self.update_folder_label()
                self.log("info", "Save folder changed", self.short_outdir())
                self.save()
        with self.lock:
            self.items.extend(new)
        unread = [it for it in new if it.info is None]
        when = f"exported {data['exported']}" if data.get("exported") else os.path.basename(path)
        extra = [f"{skipped} already in the queue"] if skipped else []
        extra += [f"{bad} unreadable"] if bad else []
        self.log("ok" if new else "info", f"Imported {len(new)} video{'s' if len(new) != 1 else ''}",
                 ", ".join([when] + extra))
        self.queue.schedule_layout()
        self.refresh_queue_header()
        self.schedule_names()
        self._load(unread)

    def build_layout(self):
        main = self.main = ctk.CTkFrame(self.root, fg_color="transparent")
        main.pack(fill="both", expand=True, padx=20, pady=(6, 16))
        main.columnconfigure(0, weight=1)
        main.rowconfigure(2, weight=1)

        # Header
        header = ctk.CTkFrame(main, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", pady=(4, 14))
        header.columnconfigure(1, weight=1)
        try:
            from PIL import Image

            logo = Image.open(E.resource_path("icon.png"))
            ctk.CTkLabel(header, text="", image=ctk.CTkImage(logo, logo, size=(40, 40))).grid(
                row=0, column=0, rowspan=2, padx=(0, 12))
        except Exception:
            pass
        ctk.CTkLabel(header, text=APP_NAME, font=T.font(22, "bold"), text_color=T.TEXT, anchor="w").grid(
            row=0, column=1, sticky="w")
        self.tagline = ctk.CTkLabel(header, text="", font=T.font(13), text_color=T.MUTED, anchor="w")
        self.tagline.grid(row=1, column=1, sticky="w")
        if self.private:
            ctk.CTkLabel(header, text="Private", font=T.font(12, "bold"), text_color=T.ACCENT_TEXT,
                         fg_color=T.ACCENT_BG, corner_radius=8, height=24, width=64).grid(
                row=0, column=1, sticky="w", padx=(T.font(22, "bold").measure(APP_NAME) + 12, 0))
        self.theme_switch = ctk.CTkSwitch(header, text="Dark mode", variable=self.dark, onvalue=True, offvalue=False,
                                          command=self.apply_theme, font=T.font(13), text_color=T.MUTED,
                                          progress_color=T.ACCENT, button_color="#ffffff",
                                          button_hover_color="#f0f0f0", fg_color=T.FIELD_HOVER)
        self.theme_switch.grid(row=0, column=2, rowspan=2, sticky="e")

        # Add bar
        add = ctk.CTkFrame(main, fg_color=T.SURFACE, corner_radius=14, border_width=1, border_color=T.BORDER)
        add.grid(row=1, column=0, sticky="ew", pady=(0, 14))
        add.columnconfigure(0, weight=1)
        self.link_entry = ctk.CTkEntry(add, height=42, corner_radius=10, border_width=0,
                                       fg_color=T.FIELD, text_color=T.TEXT, font=T.font(14),
                                       placeholder_text=self._placeholder())
        self.link_entry.grid(row=0, column=0, sticky="ew", padx=(12, 8), pady=12)
        click_anywhere(self.link_entry)
        self.link_entry.bind("<Return>", lambda e: self.add_from_entry())
        button(add, "Paste", self.paste_and_add, kind="secondary", width=80, height=42).grid(row=0, column=1, padx=(0, 8))
        button(add, "Add", self.add_from_entry, kind="primary", width=96, height=42).grid(row=0, column=2, padx=(0, 12))
        self.busy_row = ctk.CTkFrame(add, fg_color="transparent")
        self.busy_bar = ctk.CTkProgressBar(self.busy_row, mode="indeterminate", height=4, width=160,
                                           progress_color=T.ACCENT, fg_color=T.FIELD)
        self.busy_bar.pack(side="left", padx=(0, 10))
        self.busy_label = ctk.CTkLabel(self.busy_row, text="", font=T.font(13), text_color=T.MUTED, height=18)
        self.busy_label.pack(side="left")

        # Content: queue + activity on the left, side panel full height on the right
        content = ctk.CTkFrame(main, fg_color="transparent")
        content.grid(row=2, column=0, sticky="nsew")
        content.columnconfigure(0, weight=1)
        content.rowconfigure(0, weight=1)
        self.build_queue(content)
        self.build_activity(content)
        self.build_side(content)

    def build_queue(self, parent):
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        box.columnconfigure(0, weight=1)
        box.rowconfigure(2, weight=1)
        head = ctk.CTkFrame(box, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        head.columnconfigure(2, weight=1)
        ctk.CTkLabel(head, text="Queue", font=T.font(16, "bold"), text_color=T.TEXT).grid(row=0, column=0)
        self.count_label = ctk.CTkLabel(head, text="", font=T.font(13), text_color=T.MUTED)
        self.count_label.grid(row=0, column=1, padx=10)
        button(head, "Clear finished", self.clear_finished, kind="ghost", height=28, width=110).grid(row=0, column=3)
        button(head, "Remove all", self.remove_all, kind="ghost", height=28, width=96).grid(row=0, column=4)

        def empty_view(master):
            empty = ctk.CTkFrame(master, fg_color=T.SURFACE, corner_radius=14, border_width=1,
                                 border_color=T.BORDER, height=220)
            ctk.CTkLabel(empty, text="Nothing in the queue yet", font=T.font(16, "bold"),
                         text_color=T.TEXT).pack(pady=(56, 4))
            ctk.CTkLabel(empty, text="Paste a video or playlist link above.\nEach video gets its own name, "
                                     "quality and format.", font=T.font(13), text_color=T.MUTED,
                         justify="center").pack(pady=(0, 56))
            return empty

        bar = self.review_bar = ctk.CTkFrame(box, fg_color=T.WARN_BG, corner_radius=10)
        bar.columnconfigure(0, weight=1)
        self.review_label = ctk.CTkLabel(bar, text="", font=T.font(13, "bold"), text_color=T.TEXT, anchor="w")
        self.review_label.grid(row=0, column=0, sticky="ew", padx=(14, 8), pady=8)
        self.review_fix_btn = button(bar, "Fix the rest automatically", self.fix_reviewed, kind="secondary",
                                     height=30)
        self.review_fix_btn.grid(row=0, column=1, padx=(0, 6))
        self.review_dl_btn = button(bar, "Download now", self.download_reviewed, kind="primary", height=30, width=120)
        self.review_dl_btn.grid(row=0, column=2, padx=(0, 6))
        button(bar, "Show all videos", self.end_review, kind="ghost", height=30, width=120).grid(
            row=0, column=3, padx=(0, 8))

        self.queue = VirtualQueue(box, self, empty_view)
        self.queue.grid(row=2, column=0, sticky="nsew")

    def build_side(self, parent):
        panel = self.side_panel = ctk.CTkFrame(parent, fg_color=T.SURFACE, corner_radius=14, border_width=1,
                                               border_color=T.BORDER, width=300)
        panel.grid(row=0, column=1, rowspan=2, sticky="ns")
        panel.grid_propagate(False)
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(0, weight=1)
        side = self._side_scroll_area(panel)  # the settings scroll when the window is too short for them
        side.columnconfigure(0, weight=1)
        pad = {"padx": 18}

        head = ctk.CTkFrame(side, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(10, 6), **pad)
        ctk.CTkLabel(head, text="Defaults for", font=T.font(15, "bold"), text_color=T.TEXT, anchor="w").pack(
            side="left")
        self.d_site = Dropdown(head, [(k, E.defaults_name(k)) for k in DEFAULT_SITES], self.defaults_site,
                               command=self._default_site, width=150, height=30)
        self.d_site.pack(side="right")

        seg_values = self.seg_values = {"Video + audio": "Video", "Video only": "No audio", "Audio only": "Audio",
                                        E.CHAPTERS_ONLY: "Chapters"}
        self.seg_map = {v: k for k, v in seg_values.items()}
        self.mode_seg = ctk.CTkSegmentedButton(side, values=list(seg_values.values()), command=self._default_mode,
                                               font=T.font(12), height=32, corner_radius=8,
                                               fg_color=T.FIELD, unselected_color=T.FIELD,
                                               unselected_hover_color=T.FIELD_HOVER, selected_color=T.ACCENT,
                                               selected_hover_color=T.ACCENT_HOVER, text_color=T.TEXT)
        self.mode_seg.set(seg_values.get(self.defaults.mode, "Video"))
        self.mode_seg.grid(row=2, column=0, sticky="ew", pady=(0, 9), **pad)

        def field(row, label, widget):
            lbl = ctk.CTkLabel(side, text=label, font=T.font(13), text_color=T.MUTED, anchor="w", height=18)
            lbl.grid(row=row, column=0, sticky="ew", **pad)
            widget.grid(row=row + 1, column=0, sticky="ew", pady=(2, 7), **pad)
            return lbl

        self.d_quality = Dropdown(side, DEFAULT_QUALITIES, self.defaults.quality, command=self._default_changed,
                                  width=264, height=32)
        self.d_format = Dropdown(side, E.VIDEO_FORMATS, self.defaults.video_format, command=self._default_changed,
                                 width=264, height=32)
        self.d_aformat = Dropdown(side, E.AUDIO_FORMATS, self.defaults.audio_format, command=self._default_changed,
                                  width=264, height=32)
        self.d_aquality = Dropdown(side, E.AUDIO_QUALITIES, self.defaults.audio_quality,
                                   command=self._default_changed, width=264, height=32)
        self.video_fields = [field(3, "Max quality", self.d_quality), self.d_quality,
                             field(5, "Video format", self.d_format), self.d_format]
        self.format_help = ctk.CTkLabel(side, text="", font=T.font(12), text_color=T.MUTED, anchor="w",
                                        justify="left", wraplength=260)
        self.format_help.grid(row=7, column=0, sticky="ew", pady=(0, 10), **pad)
        self.video_fields.append(self.format_help)
        self.audio_fields = [field(8, "Audio format", self.d_aformat), self.d_aformat,
                             field(10, "Audio quality", self.d_aquality), self.d_aquality]
        self.d_cover = Dropdown(side, E.COVER_STYLES, self.defaults.cover, command=self._default_changed,
                                width=264, height=32)
        self.audio_fields += [field(12, "Cover art (video thumbnail)", self.d_cover), self.d_cover]
        self.d_chformat = Dropdown(side, E.CHAPTER_FORMATS, self.defaults.chapters_format,
                                   command=self._default_changed, width=264, height=32)
        self.chapters_help = ctk.CTkLabel(side, text="", font=T.font(12), text_color=T.MUTED, anchor="w",
                                          justify="left", wraplength=260)
        self.chapters_help.grid(row=5, column=0, sticky="ew", pady=(0, 10), **pad)
        self.chapters_fields = [field(3, "Chapters format", self.d_chformat), self.d_chformat, self.chapters_help]
        checks = self.checks = ctk.CTkFrame(side, fg_color="transparent")
        checks.grid(row=14, column=0, sticky="ew", pady=(0, 7), **pad)

        def check(text, var):
            box = ctk.CTkCheckBox(checks, text=text, variable=var, command=self._default_changed, font=T.font(13),
                                  text_color=T.TEXT, checkbox_width=18, checkbox_height=18, corner_radius=5,
                                  border_width=2, fg_color=T.ACCENT, hover_color=T.ACCENT_HOVER,
                                  border_color=T.BORDER_STRONG)
            box.pack(fill="x", anchor="w")
            return box

        self.tags_var = tk.BooleanVar(value=self.defaults.tags)
        self.tags_box = check("Save video info in the file", self.tags_var)
        # chapters: in the file, and/or a chapters file next to it (the same menu as on the cards)
        self.chapters_btn = button(checks, "", self._defaults_chapters_menu, kind="secondary", height=28,
                                   image=icon("list", 15, T.TEXT), compound="left", anchor="w")
        self.chapters_btn.pack(fill="x", pady=(6, 0))
        self.subs_btn = button(checks, "", self._defaults_subtitles, kind="secondary", height=28,
                               image=icon("subtitles", 15, T.TEXT), compound="left", anchor="w")
        self.subs_btn.pack(fill="x", pady=(6, 0))
        self.apply_btn = button(side, "", self.apply_defaults_to_all, kind="secondary", height=32)
        self.apply_btn.grid(row=15, column=0, sticky="ew", pady=(2, 0), **pad)

        ctk.CTkFrame(side, fg_color=T.BORDER, height=1).grid(row=16, column=0, sticky="ew", pady=10, **pad)
        ctk.CTkLabel(side, text="Save to", font=T.font(13), text_color=T.MUTED, anchor="w", height=18).grid(
            row=17, column=0, sticky="ew", **pad)
        self.folder_label = ctk.CTkLabel(side, text="", font=T.font(13), text_color=T.TEXT, anchor="w", height=22)
        self.folder_label.grid(row=18, column=0, sticky="ew", pady=(0, 6), **pad)
        frow = ctk.CTkFrame(side, fg_color="transparent")
        frow.grid(row=19, column=0, sticky="ew", **pad)
        button(frow, "Change…", self.choose_folder, kind="secondary", height=30, width=124).pack(side="left")
        button(frow, "Open", self.open_folder, kind="ghost", height=30, width=80).pack(side="left", padx=(8, 0))
        ctk.CTkFrame(side, fg_color="transparent", height=4).grid(row=20, column=0)

        # always in view, under the scrolling part
        bottom = self.bottom_area = ctk.CTkFrame(panel, fg_color="transparent")
        bottom.grid(row=1, column=0, sticky="sew", pady=(6, 14), **pad)
        bottom.columnconfigure(0, weight=1)
        self.summary = ctk.CTkLabel(bottom, text="", font=T.font(13), text_color=T.MUTED, anchor="w")
        self.summary.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        self.download_btn = button(bottom, "Download all", self.download_all, kind="primary", height=44)
        self.download_btn.grid(row=1, column=0, sticky="ew")
        self.cancel_btn = button(bottom, "Cancel", self.cancel_all, kind="danger", height=44, width=80)
        self.cancel_btn.grid(row=1, column=1, padx=(8, 0))
        self.cancel_btn.configure(state="disabled")

        self.update_folder_label()
        self._show_site_defaults()

    def _side_scroll_area(self, panel):
        """A frame in panel that scrolls (wheel or bar) when it's taller than the room it has. The bar only shows
        then, in the panel's right margin, so the fields keep their width."""
        canvas = self.side_canvas = tk.Canvas(panel, highlightthickness=0, bd=0, bg=T.pick(T.SURFACE))
        canvas.grid(row=0, column=0, sticky="nsew", padx=2, pady=(2, 0))  # (inside the panel's border)
        inner = ctk.CTkFrame(canvas, fg_color=T.SURFACE, corner_radius=0)
        item = canvas.create_window(0, 0, window=inner, anchor="nw")
        def scroll(*args):
            PopupMenu.close_current()  # a dropdown's list would stay where its field was
            canvas.yview(*args)
        bar = self.side_bar = ctk.CTkScrollbar(panel, command=scroll, button_color=T.FIELD_HOVER,
                                               button_hover_color=T.BORDER_STRONG, fg_color="transparent", width=12)
        canvas.configure(yscrollcommand=bar.set)

        def fit(_e=None):
            canvas.itemconfigure(item, width=canvas.winfo_width())
            canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), inner.winfo_reqheight()))
            if inner.winfo_reqheight() > canvas.winfo_height() + 1:
                bar.place(in_=canvas, relx=1.0, x=1, rely=0.0, relheight=1.0, anchor="ne")
            else:
                bar.place_forget()
                canvas.yview_moveto(0)
        canvas.bind("<Configure>", fit)
        inner.bind("<Configure>", fit)

        def wheel(e):
            if not bar.winfo_ismapped():
                return
            try:
                w = panel.winfo_containing(e.x_root, e.y_root)
            except (KeyError, tk.TclError):
                return
            if w is not None and str(w).startswith(str(panel)) and not str(w).startswith(str(self.bottom_area)):
                PopupMenu.close_current()
                # (a touchpad sends small steps: what's left of one is added to the next, not lost)
                rest[0] += -e.delta / 120 * 3
                n = int(rest[0])
                rest[0] -= n
                if n:
                    canvas.yview_scroll(n, "units")
        rest = [0.0]
        self._side_wheel = wheel
        self.root.bind_all("<MouseWheel>", wheel, add="+")
        canvas.configure(yscrollincrement=12)
        return inner

    def build_activity(self, parent):
        box = self.activity = ctk.CTkFrame(parent, fg_color=T.SURFACE, corner_radius=14, border_width=1,
                                           border_color=T.BORDER)
        box.grid(row=1, column=0, sticky="ew", pady=(12, 0), padx=(0, 14))
        box.columnconfigure(0, weight=1)
        # drag the grip on the top edge to make the log taller or shorter (double-click: back to normal)
        grip = ctk.CTkFrame(box, height=12, fg_color="transparent", cursor="sb_v_double_arrow")
        grip.grid(row=0, column=0, sticky="ew", padx=14, pady=(2, 0))
        pill = ctk.CTkFrame(grip, width=44, height=4, corner_radius=2, fg_color=T.BORDER_STRONG,
                            cursor="sb_v_double_arrow")
        pill.place(relx=0.5, rely=0.5, anchor="center")
        for w in (grip, pill):
            w.bind("<ButtonPress-1>", self._log_drag_start)
            w.bind("<B1-Motion>", self._log_drag)
            w.bind("<ButtonRelease-1>", lambda e: self.save())
            w.bind("<Double-Button-1>", lambda e: self.set_log_height(118))
        head = ctk.CTkFrame(box, fg_color="transparent", height=36)
        head.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 6))
        head.columnconfigure(1, weight=1)
        self.log_toggle = button(head, "", self.toggle_log, kind="ghost", height=26, anchor="w", width=150,
                                 text_color=T.TEXT, font=T.font(14, "bold"))
        self.log_toggle.grid(row=0, column=0, sticky="w")
        self.log_count = ctk.CTkLabel(head, text="", font=T.font(12), text_color=T.MUTED)
        self.log_count.grid(row=0, column=1, sticky="w")
        button(head, "Copy", self.copy_log, kind="ghost", height=26, width=60).grid(row=0, column=2)
        button(head, "Clear", self.clear_log, kind="ghost", height=26, width=60).grid(row=0, column=3)
        self.log_height = 118
        self.log_box = ctk.CTkTextbox(box, height=self.log_height, fg_color=T.FIELD, corner_radius=10, border_width=0,
                                      font=T.font(13), text_color=T.TEXT, wrap="word", activate_scrollbars=True,
                                      scrollbar_button_color=T.FIELD_HOVER)
        self.log_box.configure(state="disabled")
        self.set_log_height(settings_from(load_settings())["log_height"], save=False)
        self.apply_log_visibility()

    # ---- theme -----------------------------------------------------------------------
    def toggle_dark(self):
        self.dark.set(not self.dark.get())
        self.apply_theme()

    def apply_theme(self):
        PopupMenu.close_current()
        with frozen(self.root):  # shown at once when it's all recoloured
            ctk.set_appearance_mode("dark" if self.dark.get() else "light")
            self._after_theme()
            self.root.update_idletasks()
        dark_titlebar(self.root)

    def _after_theme(self):
        self.queue.layout()  # now, not at idle: it is part of the one repaint
        self.side_canvas.configure(bg=T.pick(T.SURFACE))
        self.menubar.repaint()
        for tag, color in T.LOG_LEVELS.items():
            self.log_box.tag_config(tag, foreground=T.pick(color))
        self.log_box.tag_config("time", foreground=T.pick(T.FAINT))
        self.log_box.tag_config("detail", foreground=T.pick(T.MUTED))
        self.log_box.tag_config("msg", foreground=T.pick(T.TEXT))
        self.save()

    # ---- adding videos ------------------------------------------------------------------
    def paste_and_add(self):
        try:
            text = self.root.clipboard_get()
        except tk.TclError:
            text = ""
        if not text.strip():
            self.log("warn", "Clipboard is empty")
            return
        self.add_links(text)

    def add_from_entry(self):
        text = self.link_entry.get()
        if text.strip():
            self.link_entry.delete(0, "end")
            self.add_links(text)

    def add_links(self, text):
        urls = [trim_link(u) for u in re.findall(
            r"https?://\S+|spotify:(?:user:[^:\s]+:)?(?:track|album|playlist|artist|episode|show):\w+", text)]
        if not urls:  # links written without https:// ("youtube.com/watch?v=…", "www.site.com/…"), not words
            urls = ["https://" + trim_link(t) for t in text.split()
                    if re.match(r"(?:www\.)?[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}/\S", t, re.I) or t.lower().startswith("www.")]
        if not urls:
            self.log("warn", "That doesn't look like a link", ellipsize(text.strip(), 60))
            return
        for url in urls:
            url = E.social_url(url)
            if AhetxyIE.suitable(url) and AhetxyIE._match_valid_url(url).group("id"):
                if not ChoiceDialog.ask(
                        self.root, "Ahetxy download", "Open this page in your browser to verify the download?",
                        [("Cancel", None, "ghost"), ("Open page", True, "primary")], width=460):
                    continue
                webbrowser.open(url)
                link = simpledialog.askstring(
                    "Ahetxy download",
                    "Choose Download on the site and complete verification.\n"
                    "When the download starts, pause it and open browser downloads (Ctrl+J).\n"
                    "Copy the download link and paste it here. Leave the browser download paused.",
                    parent=self.root)
                if not link or not AhetxyIE.authorize(url, link.strip()):
                    if link:
                        self.log("warn", "Expected an Ahetxy download link", "Use https://ahetxy.org/api/videos/stream/…")
                    continue
            kind = E.classify_link(url)
            if kind == "playlist":
                self.read_playlist(url)
            elif kind == "video_in_playlist":
                choice = ChoiceDialog.ask(
                    self.root, "This video is part of a playlist",
                    "Download just this video, or open the playlist and choose which videos you want?",
                    [("Cancel", None, "ghost"), ("Choose from playlist", "playlist", "secondary"),
                     ("Just this video", "video", "primary")], width=480)
                if choice == "video":
                    self.add_video(E.video_url(url))
                elif choice == "playlist":
                    self.read_playlist(E.playlist_url(url))
            else:
                self.add_video(url)

    def add_video(self, url, title="", channel="", duration=0, video_id="", layout=True, info=None):
        """info: what's already known about it (then nothing is asked until it's downloaded or cut)."""
        it = Item(url, title, channel, duration, video_id)
        it.settings = self.defaults_for(url).copy()
        fit_site(it)
        if info is not None:
            it.info, it.status = info, "ready"
            it.settings.quality = pick_quality(self.defaults_for(url).quality, info.heights)
        with self.lock:
            self.items.append(it)
        if info is None:
            self._load([it])
        if layout:
            self.queue.schedule_layout()
            self.refresh_queue_header()
            self.schedule_names()
        return it

    def add_stream(self):
        """File > Add stream link (m3u8)…: a link with its key, IV, Referer or name (the clipboard's m3u8 link, if
        it has one, is filled in)."""
        try:
            clip = self.root.clipboard_get().strip()
        except tk.TclError:
            clip = ""
        got = StreamDialog.ask(self.root, clip if E.is_stream_link(clip) and not any(c.isspace() for c in clip) else "")
        if got:
            url, opts = got
            E.set_stream(url, opts)
            self.add_video(url, title=opts.get("name", ""))

    def edit_stream(self, it):
        """A stream card's right-click > Stream key and Referer…: changed, it is read again."""
        got = StreamDialog.ask(self.root, it.url, E.stream_options(it.url), editing=True)
        if not got:
            return
        old = E.stream_options(it.url)
        E.set_stream(it.url, got[1])
        if got[1].get("name") and got[1]["name"] != old.get("name"):
            it.filename = E.safe_filename(got[1]["name"])
            self.queue.set_name(it, it.filename)
        if E.stream_options(it.url) != old:
            it.info = None
            self._reload([it])

    def _split_post(self, it, multi):
        """An X / Instagram post with several videos: a card for each, where the post's card was."""
        if it not in self.items or it.status != "fetching":
            return
        news = []
        for url, raw in zip(multi.urls, multi.infos):
            info = E.video_info(raw, url)
            n = Item(url, info.title, info.channel, info.duration, info.video_id)
            n.settings = it.settings.copy()
            n.info, n.status = info, "ready"
            n.settings.quality = pick_quality(self.defaults_for(url).quality, info.heights)
            news.append(n)
        with self.lock:
            k = self.items.index(it)
            self.items[k:k + 1] = news
        self.log("info", f"The post has {len(news)} videos: a card for each", ellipsize(news[0].title, 60))
        self.queue.layout()
        self.refresh_queue_header()
        self.schedule_names()

    def _became_playlist(self, it, url):
        """A link read as one video is a list (a channel, an album, a set on a site the app doesn't know the links
        of): its card goes, and the playlist picker opens for it."""
        if it not in self.items or it.status != "fetching":
            return
        self.remove_items([it])
        self.read_playlist(url)

    def _info_known(self, it, info):
        """A playlist video was read, for its download or cut."""
        if it.info is None or it.info.full:
            return
        it.info = info
        it.settings.quality = pick_quality(it.settings.quality, info.heights)
        if it.card:
            it.card.render()

    def _info_ready(self, it, info):
        it.info = info
        it.title = info.title
        it.settings.quality = pick_quality(self.defaults_for(it.url).quality, info.heights)
        fit_site(it)
        for site in E.signin_refused - self.signin_warned:  # (once per site while the app is open)
            self.signin_warned.add(site)
            self.log("warn", f"{E.site_name(site)} refused the sign-in",
                     "public posts are read without it. The account may be locked for now (check it in the "
                     "browser), or the sign-in expired")
        if not it.filename.strip():
            it.filename = E.safe_filename(info.title)
        it.status = "ready"
        self.queue.set_name(it, it.filename)
        self.refresh_queue_header()
        self.schedule_names()

    def _info_failed(self, it, message, block="", transient=False):
        if it not in self.items or it.status != "fetching":
            return  # (removed meanwhile)
        name = ellipsize(it.title or it.url, 50)
        if block:  # about this computer, not about the video: it can be loaded later
            self._set_blocked(it, block)
            self.log("warn", "Not loaded", f"{name}: {message}")
        elif transient:  # no connection, a timeout, the site's server failing: it stays, with Retry
            it.status, it.error = "blocked", f"Not loaded: {message}. Retry when the connection works."
            self.log("warn", "Not loaded", f"{name}: {message}")
        else:
            it.status, it.error = "unavailable", message
            self.log("error", "Can't download", f"{name}: {message}")
        if it.card:
            it.card.render()
        self.refresh_queue_header()

    @staticmethod
    def _set_blocked(it, block):
        it.status, it.error = "blocked", f"{block}. Wait a while, then Retry."

    def read_playlist(self, url):
        self.reading += 1
        self._update_busy()
        self.log("info", "Reading playlist…", url)

        def work():
            try:
                pl = E.fetch_playlist(url)
            except Exception as ex:
                self.call_soon(self._playlist_failed, E.clean_error(ex))
                return
            self.call_soon(self._playlist_ready, pl)

        threading.Thread(target=work, daemon=True).start()

    def _playlist_failed(self, message):
        self.reading -= 1
        self._update_busy()
        self.log("error", "Couldn't read playlist", message)

    def _playlist_ready(self, pl):
        self.reading -= 1
        self._update_busy()
        bad = len(pl.entries) - len(pl.available)
        self.log("info", f"Playlist: {ellipsize(pl.title, 60)}",
                 f"{len(pl.entries)} videos" + (f", {bad} unavailable" if bad else ""))
        if getattr(pl, "note", ""):  # (what the list is missing: a long Spotify playlist's rest, say)
            self.log("warn", f"Playlist: {ellipsize(pl.title, 60)}", pl.note)
        PlaylistDialog(self, pl, self._add_entries)

    def _add_entries(self, entries):
        for e in entries:
            # (a list that only gives ids, as Dailymotion's: the card is read, so it shows the real title)
            info = E.light_info(e) if e.title and e.title != e.video_id and E.classify_link(e.url) == "video" \
                else None
            self.add_video(e.url, e.title, e.channel, e.duration, e.video_id, layout=False, info=info)
        self.queue.schedule_layout()
        self.refresh_queue_header()
        self.schedule_names()
        if entries:
            self.log("ok", f"Added {len(entries)} video{'s' if len(entries) != 1 else ''} from the playlist")

    def _update_busy(self):
        if self.reading > 0:
            self.busy_label.configure(text="Reading playlist…" if self.reading == 1 else
                                      f"Reading {self.reading} playlists…")
            self.busy_row.grid(row=1, column=0, columnspan=3, sticky="w", padx=14, pady=(0, 10))
            self.busy_bar.start()
        else:
            self.busy_bar.stop()
            self.busy_row.grid_remove()

    # ---- queue management -------------------------------------------------------------
    def remove_items(self, doomed):
        doomed = [it for it in doomed if it.status not in ("downloading", "processing")]
        if not doomed:
            return
        gone = set(map(id, doomed))
        with self.lock:
            self.items[:] = [it for it in self.items if id(it) not in gone]
        for it in doomed:
            if it.status not in ("done", "unavailable"):  # may have a partial download
                E.remove_work_dir(it.work_outdir or self.outdir, it.uid)
        self.queue.layout()
        self.refresh_queue_header()
        self.schedule_names()

    def remove_item(self, it):
        self.remove_items([it])

    def remove_all(self):
        doomed = [it for it in self.items if it.status not in ("downloading", "processing")]
        if not self._confirm_remove(doomed):
            return
        self.remove_items(doomed)

    def _confirm_remove(self, doomed):
        """Ask before removing videos that aren't downloaded yet (only finished ones go without asking)."""
        todo = sum(1 for it in doomed if it.status not in ("done", "unavailable"))
        if not todo:
            return True
        n = len(doomed)
        title = "Remove the video from the queue?" if n == 1 else f"Remove all {n} videos from the queue?"
        if n == 1:
            text = ("It isn't downloaded yet. Its name, cut and settings are lost, and a partly downloaded file is "
                    "deleted. This can't be undone.")
        else:
            text = (f"{'None of them are downloaded' if todo == n else f'{todo} of them are not downloaded'} yet. "
                    "Their names, cuts and settings are lost, and partly downloaded files are deleted. This can't be "
                    "undone.")
        if todo < n:
            text += " Finished files stay in the folder."
        if any(it.status in ("downloading", "processing") for it in self.items):
            text += " The video being downloaded now stays."
        return ChoiceDialog.ask(self.root, title, text, [("Keep it" if n == 1 else "Keep them", None, "ghost"),
                                                         ("Remove" if n == 1 else "Remove all", "remove", "danger")],
                                width=480) == "remove"

    def clear_finished(self):
        self.remove_items([i for i in self.items if i.status in ("done", "unavailable")])

    def update_item(self, it, status=None, frac=None, detail=None):
        if status is not None:
            it.status = status
        if frac is not None:
            it.frac = frac
        if detail is not None:
            it.detail = detail
        if it.card:
            it.card.render_status()
            it.card.refresh_controls()

    def retry_item(self, it):
        if it.status == "blocked":  # its info was never read
            self._reload([it])
            return
        if it.info is None:
            return
        it.error = ""
        self.update_item(it, "ready", 0.0, "")
        self.refresh_queue_header()

    def choose_logins(self):
        got = LoginsDialog.ask(self.root, E.logins)
        if got is None or got == E.logins:
            return
        E.logins.update(got)
        E.signin_refused.clear()  # (a new sign-in gets its own chance)
        self.signin_warned.clear()
        self.save()
        again = [it for it in self.items if E.site_info(it.url) and E.site_info(it.url).login
                 and (it.status in ("unavailable", "blocked") or it.status == "failed" and it.info is None)]
        self.log("info", "Sign-ins", describe_logins(E.logins) +
                 (f"; loading {len(again)} video{'s' if len(again) != 1 else ''} again" if again else ""))
        self._reload(again)

    def retry_failed(self):
        for it in self.items:
            if it.status in ("failed", "cancelled"):
                self.retry_item(it)
        self._reload([it for it in self.items if it.status == "blocked"])

    def _reload(self, items):
        for it in items:
            it.error = ""
            self.update_item(it, "fetching", 0.0, "")
        self._load(items)
        self.refresh_queue_header()

    def refresh_queue_header(self):
        """Coalesced: many events in a row (a 500-video playlist) cost one header update."""
        if self._header_job is None:
            self._header_job = self.root.after(120, self._refresh_queue_header)

    def _refresh_queue_header(self):
        self._header_job = None
        n = len(self.items)
        counts = {}
        for it in self.items:
            counts[it.status] = counts.get(it.status, 0) + 1
        self.count_label.configure(text=f"{n} video{'s' if n != 1 else ''}" if n else "")
        parts = []
        for key, label in (("done", "done"), ("downloading", "downloading"), ("processing", "processing"),
                           ("queued", "queued"), ("ready", "ready"), ("fetching", "loading"), ("failed", "failed"),
                           ("cancelled", "cancelled"), ("blocked", "not loaded"), ("unavailable", "unavailable")):
            if counts.get(key):
                parts.append(f"{counts[key]} {label}")
        self.summary.configure(text=" · ".join(parts) if parts else "Add videos to get started")
        runnable = sum(counts.get(k, 0) for k in ("ready", "failed", "cancelled"))
        running = bool(self.runner and self.runner.is_alive())
        if running:
            self.download_btn.configure(text="Downloading…", state="disabled")
        else:
            self.download_btn.configure(text=f"Download all ({runnable})" if runnable else "Download all",
                                        state="normal" if runnable else "disabled")
        self.cancel_btn.configure(state="normal" if running else "disabled")

    # ---- defaults panel -------------------------------------------------------------------
    @property
    def defaults(self):
        """The defaults the panel shows (the site chosen at its top)."""
        return self.site_defaults[self.defaults_site]

    def defaults_for(self, url):
        """The defaults a new card from this link starts with."""
        return self.site_defaults[E.defaults_key(E.site_of(url))]

    def _default_site(self, site):
        self.defaults_site = site
        self._show_site_defaults()
        self.save()

    def _show_site_defaults(self):
        site, d = self.defaults_site, self.defaults
        modes = E.site_modes(site)
        d.mode = E.fit_mode(site, d.mode)
        values = [v for k, v in self.seg_values.items() if k in modes]
        self.mode_seg.configure(values=values)
        for i in range(len(values), len(self.seg_values)):  # (it keeps a dropped button's column stretching)
            self.mode_seg.grid_columnconfigure(i, weight=0, minsize=0)
        self.mode_seg.set(self.seg_values.get(d.mode, "Video"))
        qualities = E.site_qualities(site)
        if d.quality not in qualities:  # (e.g. 2160p copied from YouTube's: above all the site has, so Best)
            n = int(d.quality.rstrip("p")) if d.quality.rstrip("p").isdigit() else 0
            fits = [q for q in qualities[1:] if int(q.rstrip("p")) <= n]
            d.quality = fits[0] if fits and n <= int(qualities[1].rstrip("p")) else "Best"
        self.d_quality.set_values(qualities, d.quality)
        self.d_format.set(d.video_format)
        self.d_aformat.set(d.audio_format)
        self.d_aquality.set(d.audio_quality)
        self.d_cover.set(d.cover)
        self.d_chformat.set(d.chapters_format)
        self.tags_var.set(d.tags)
        self.refresh_default_fields()

    def _default_mode(self, value):
        self.defaults.mode = self.seg_map[value]
        self.refresh_default_fields()
        self.save()

    def _default_changed(self, *_):
        d = self.defaults
        d.quality = self.d_quality.get()
        d.video_format = self.d_format.get()
        d.audio_format = self.d_aformat.get()
        d.audio_quality = self.d_aquality.get()
        d.tags = bool(self.tags_var.get())
        d.chapters_format = self.d_chformat.get()
        d.cover = self.d_cover.get()
        self.refresh_default_fields()
        self.save()

    def _defaults_chapters_menu(self):
        b = self.chapters_btn
        p = PopupMenu.current
        if p is not None and getattr(p, "_defaults_chapters", False):
            return
        menu = PopupMenu(self.root, chapters_menu(self.defaults, lambda: (self.refresh_default_fields(), self.save())),
                         b.winfo_rootx(), b.winfo_rooty() + b.winfo_height() + 4, min_width=b.winfo_width(),
                         flip_y=b.winfo_rooty() - 4)
        menu._defaults_chapters = True

    def _defaults_subtitles(self):
        PopupMenu.close_current()
        heading = (f"Defaults for new {E.defaults_name(self.defaults_site)} videos" if self.defaults_site != "other"
                   else "Defaults for new videos from other sites")
        if SubtitlesDialog.ask(self.root, self.defaults, None, heading):
            self.refresh_default_fields()
            self.save()

    def open_subtitles(self, it):
        if it.settings is None or it.info is None or it.status not in EDITABLE:
            return
        PopupMenu.close_current()
        heading = ellipsize(it.info.title or it.title or it.url, 70)
        if it.info.subtitles is None:
            heading += "\nIts languages are read when it's downloaded: tick the ones to take if it has them."
        s = it.settings.copy()  # (taken over only if the card didn't start downloading while the window was open)
        if SubtitlesDialog.ask(self.root, s, it.info.subtitles, heading) and self.can_edit(it, "Subtitles"):
            it.settings.__dict__.update(s.__dict__)
            self.queue.refresh(it)
            self.schedule_names()  # its subtitle files may take a name in the folder

    def can_edit(self, it, what):
        """Whether a card's choices can still change: not once its download started (the download took its own
        copy of them, so a change would be shown on the card but not be in the file)."""
        if it in self.items and it.status in EDITABLE:
            return True
        if it in self.items:
            self.log("warn", f"{what} not changed: {ellipsize(it.title, 60)}", "It's downloading already.")
        return False

    def refresh_default_fields(self):
        audio = self.defaults.mode == "Audio only"
        chapters = self.defaults.mode == E.CHAPTERS_ONLY
        for w in self.video_fields:
            w.grid_remove() if audio or chapters else w.grid()
        for w in self.audio_fields:
            w.grid() if audio else w.grid_remove()
        for w in self.chapters_fields:
            w.grid() if chapters else w.grid_remove()
        self.chapters_help.configure(text=CHAPTER_FORMAT_HELP.get(self.defaults.chapters_format, "") +
                                     "\n\nNothing is downloaded. With a cut: the chapters in it, timed from its start.")
        self.checks.grid_remove() if chapters else self.checks.grid()
        extras = E.site_extras(self.defaults_site)  # posts have neither chapters nor subtitles
        for b in (self.chapters_btn, self.subs_btn):
            b.pack_forget()
            if extras:
                b.pack(fill="x", pady=(6, 0))
        self.apply_btn.configure(text=f"Apply to {E.defaults_name(self.defaults_site)} videos in queue"
                                 if self.defaults_site != "other" else "Apply to other sites' videos in queue")
        self.chapters_btn.configure(text=defaults_chapters_label(self.defaults))
        self.subs_btn.configure(text=defaults_subtitles_label(self.defaults))
        self.format_help.configure(text=E.VIDEO_FORMAT_HELP.get(self.defaults.video_format, ""))
        self.d_aquality.set_state("disabled" if self.defaults.audio_format in E.LOSSLESS else "normal")
        self.d_cover.set_state("disabled" if self.defaults.audio_format in E.NO_COVER_FORMATS else "normal")

    def apply_defaults_to_all(self):
        d, n = self.defaults, 0
        for it in self.items:
            if it.status not in ("ready", "failed", "cancelled", "queued", "fetching", "blocked"):
                continue
            if self.defaults_for(it.url) is not d:  # only the cards of the site the panel shows
                continue
            s = it.settings
            s.mode, s.video_format, s.audio_format, s.audio_quality, s.tags, s.cover, s.chapters = (
                d.mode, d.video_format, d.audio_format, d.audio_quality, d.tags, d.cover, d.chapters)
            s.chapters_format, s.chapters_file = d.chapters_format, d.chapters_file
            s.subs_prefs, s.subs_langs = list(d.subs_prefs), None
            s.subs_embed, s.subs_file, s.subs_format = d.subs_embed, d.subs_file, d.subs_format
            s.quality = pick_quality(d.quality, it.info.heights) if it.info else d.quality
            fit_site(it)
            if it.card and it.info:
                it.card.refresh_controls()
            n += 1
        self.schedule_names()
        self.log("info", f"Applied the {E.defaults_name(self.defaults_site)} defaults to {n} "
                         f"video{'s' if n != 1 else ''}")

    def update_folder_label(self):
        self.folder_label.configure(text=self.short_outdir())

    def short_outdir(self):
        p = self.outdir
        home = os.path.expanduser("~")
        if p.lower().startswith(home.lower()):
            p = "~" + p[len(home):]
        if len(p) > 36:  # keep the end of the path, it's the part that tells folders apart
            parts = p.split(os.sep)
            tail = parts[-1]
            for part in reversed(parts[:-1]):
                if len(part) + len(tail) + 3 > 34:
                    break
                tail = part + os.sep + tail
            p = parts[0] + os.sep + "…" + os.sep + tail
        return p

    def choose_folder(self):
        d = filedialog.askdirectory(initialdir=self.outdir, parent=self.root)
        if d and self._folder_fits(os.path.normpath(d)):
            self.outdir = os.path.normpath(d)
            self.update_folder_label()
            self.log("info", "Save folder changed", self.short_outdir())
            self.save()
            self.schedule_names()

    def _folder_reachable(self):
        """The save folder, or the drive it's on, is there (a missing folder on it is made when downloading). When
        the drive isn't (a USB or network drive not connected), ask: wait, or choose another folder."""
        path = self.outdir
        root = os.path.splitdrive(path)[0] + os.sep if os.path.splitdrive(path)[0] else os.path.dirname(path)
        if os.path.isdir(path) or (root and os.path.isdir(root)):
            return True
        choice = ChoiceDialog.ask(self.root, "The save folder isn't there",
                                  f"{path} can't be reached: its drive may not be connected. Connect it and download "
                                  "again, or save somewhere else.",
                                  [("Cancel", None, "ghost"), ("Use Downloads", "downloads", "secondary"),
                                   ("Choose a folder…", "choose", "primary")], width=520)
        if choice == "downloads":
            self.outdir = default_download_dir()
        elif choice == "choose":
            d = filedialog.askdirectory(parent=self.root, title="Save to")
            if not d:
                return False
            self.outdir = os.path.normpath(d)
        else:
            return False
        self.update_folder_label()
        self.log("info", "Save folder changed", self.short_outdir())
        self.save()
        self.schedule_names()
        return True

    def _folder_fits(self, path):
        if not N.folder_too_long(path):
            return True
        ChoiceDialog.ask(self.root, "This folder's path is too long",
                         f"It has {N.length(path)} characters, which leaves no room for file names: Windows allows "
                         f"about 260 for folder and name together. Choose a folder with up to {N.MAX_FOLDER}.",
                         [("OK", None, "primary")])
        return False

    def open_folder(self):
        if os.path.isdir(self.outdir):
            os.startfile(self.outdir)

    # ---- file names ------------------------------------------------------------------------------
    def schedule_names(self):
        """Re-check every name soon (coalesces bursts: typing, adding a playlist)."""
        if self._names_job is None:
            self._names_job = self.root.after(150, self.update_names)

    def update_names(self):
        if self._names_job is not None:
            self.root.after_cancel(self._names_job)
            self._names_job = None
        live = [it for it in self.items if it.status not in ("unavailable", "done")]
        plans = N.plan([(id(it), it.filename, it.title, E.final_ext(it.settings), subtitle_files(it)) for it in live],
                       self.outdir)
        for it in self.items:
            p = plans.get(id(it))
            it.name_problems = p.problems if p else []
            it.final_name = f"{p.final}.{p.ext}" if p else ""
            if it.card:
                it.card.render_name_hint()
        self.refresh_review_bar()
        return plans

    def set_filename(self, it, name):
        self.queue.set_name(it, name)  # first, so the old name goes on the undo list
        it.filename = name

    def fix_names(self, items):
        """Take the adjusted names (what the warning promised) as the names to use."""
        plans = self.update_names()
        for it in items:
            p = plans.get(id(it))
            if p is not None:
                self.set_filename(it, p.final)
        self.update_names()
        self.log("info", f"Renamed {len(items)} video{'s' if len(items) != 1 else ''} to avoid name problems")

    def start_review(self, items, todo=None):
        """Show only these cards to rename them. todo: what was being downloaded when the names were asked about
        (one card's Download, or Download all): the bar's Download now downloads that."""
        for it in self.items:
            it.reviewing = False
        for it in items:
            it.reviewing = True
        self.review_todo = list(todo if todo is not None else items)
        self.queue.set_filter(lambda it: it.reviewing)
        self.update_names()

    def download_reviewed(self):
        todo = [it for it in getattr(self, "review_todo", []) if it in self.items]
        self.end_review()
        if len(todo) == 1:
            self.download_now(todo[0])
        elif todo and not (self.runner and self.runner.is_alive()):
            self._start(todo)
        else:
            self.download_all()

    def end_review(self):
        for it in self.items:
            it.reviewing = False
        self.queue.set_filter(None)
        self.update_names()

    def fix_reviewed(self):
        self.fix_names([it for it in self.items if it.reviewing and it.name_problems])

    def refresh_review_bar(self):
        if self.queue.filter is None:
            self.review_bar.grid_remove()
            return
        shown = [it for it in self.items if it.reviewing]
        left = sum(1 for it in shown if it.name_problems)
        if left:
            self.review_label.configure(
                text=f"⚠  Showing the {len(shown)} video{'s' if len(shown) != 1 else ''} with name problems  ·  "
                     f"{left} left to fix")
            self.review_fix_btn.grid()
            self.review_dl_btn.grid_remove()
            self.review_bar.configure(fg_color=T.WARN_BG)
        else:
            self.review_label.configure(text="✓  All names are fine now")
            self.review_fix_btn.grid_remove()
            self.review_dl_btn.grid()
            self.review_bar.configure(fg_color=T.SUCCESS_BG)
        self.review_bar.grid(row=1, column=0, sticky="ew", pady=(0, 8))

    # ---- downloading ---------------------------------------------------------------------------
    def download_all(self):
        if self.runner and self.runner.is_alive():
            return
        self._start([it for it in self.items if it.status in ("ready", "failed", "cancelled")])

    def download_now(self, it):
        """One card's Download: just this video now; while others download, it goes next."""
        if it.info is None or it not in self.items or it.status not in ("ready", "failed", "cancelled", "queued"):
            return
        if it.status != "queued":
            self.update_names()
            if it.name_problems:
                choice = NameDialog.ask(self.root, [it])
                if choice is None:
                    return
                if choice == "review":
                    self.start_review([it])
                    return
                self.fix_names([it])
        with self.lock:
            running = self.runner is not None and self.runner.is_alive() and not self.run_ending
            if running:
                if it in self.first_up:
                    self.first_up.remove(it)
                self.first_up.append(it)
                it.status = "queued"
        if running:
            self.update_item(it, "queued", 0.0, "Next")
            self.log("info", "Downloading next", ellipsize(it.info.title or it.title, 60))
            self.refresh_queue_header()
        elif self.runner is None or not self.runner.is_alive():
            self._start([it])
        else:  # the run is just ending: start this one once it has
            self.root.after(300, lambda: self.download_now(it))

    def _next_queued(self):
        """(under self.lock) What downloads next: cards whose Download was pressed first, else the queue's order.
        Cards of a site that is limiting requests in this run are passed over (they're set back to Ready)."""
        blocked = getattr(self, "blocked_sites", {})
        for i in self.items:
            if i.status == "queued" and blocked and E.limit_key(i.url) in blocked:
                i.status = "ready"
                self.call_soon(self._blocked, i, blocked[E.limit_key(i.url)])
        self.first_up = [i for i in self.first_up if i.status == "queued" and i in self.items]
        if self.first_up:
            return self.first_up[0]
        return next((i for i in self.items if i.status == "queued"), None)

    def _start(self, todo):
        if not todo or not self._folder_reachable() or not self._folder_fits(self.outdir):
            return
        self.update_names()
        bad = [it for it in todo if it.name_problems]
        if bad:
            choice = NameDialog.ask(self.root, bad)
            if choice is None:
                return
            if choice == "review":
                self.start_review(bad, todo)
                return
            self.fix_names(bad)
        if self.queue.filter is not None:
            self.end_review()
        with self.lock:
            todo = [it for it in todo if it.status in ("ready", "failed", "cancelled")]
            for it in todo:
                it.status = "queued"
        for it in todo:
            self.update_item(it, "queued", 0.0, "Waiting…")
        self.cancel_flag.clear()
        self.run_ending = False
        self.runner = threading.Thread(target=self._run_queue, daemon=True)
        self.runner.start()
        self.log("info", f"Downloading {len(todo)} video{'s' if len(todo) != 1 else ''}", f"to {self.short_outdir()}")
        self.refresh_queue_header()

    def cancel_all(self):
        if not (self.runner and self.runner.is_alive()):
            return
        left = sum(1 for it in self.items if it.status in ("queued", "downloading", "processing"))
        what = "1 video is" if left == 1 else f"{left} videos are"
        choice = ChoiceDialog.ask(self.root, "Stop downloading?",
                                  f"{what} still to download. {'It stays' if left == 1 else 'They stay'} in the queue: "
                                  "Download all continues them, and the video being downloaded now continues where "
                                  "it stopped.", [("Keep downloading", None, "ghost"), ("Stop", "stop", "danger")],
                                  width=480)
        if choice == "stop" and self.runner and self.runner.is_alive():
            self.cancel_flag.set()
            self.cancel_btn.configure(state="disabled")
            self.log("warn", "Cancelling…")

    def _run_queue(self):
        """Downloads one video after the other. Cutting, converting, tags and cover run on a second worker
        (_process_work), so the next download starts while the last one is still being processed."""
        self.blocked_sites = {}  # site (E.limit_key) -> why it stopped answering in this run
        self.run_items = set()  # (ids of) the cards this run downloaded or tried
        to_process = queue.Queue()
        processor = threading.Thread(target=self._process_work, args=(to_process,), daemon=True)
        processor.start()
        first = True
        while True:
            if not first:
                self._pause()  # (returns at once when cancelled or nothing is left)
            with self.lock:
                # "nothing more" and run_ending are decided together, so a card's Download pressed from now on waits
                # for this run to end and then starts its own, instead of being queued here after the last look
                it = None if self.cancel_flag.is_set() else self._next_queued()
                if it is None:
                    self.run_ending = True
                    break
                it.status = "downloading"
                self.run_items.add(id(it))
            first = False
            job = self._download_one(it)
            if job:
                to_process.put(job)
        to_process.put(None)
        processor.join()
        with self.lock:
            self.first_up = []
            for i in self.items:
                if i.status == "queued":
                    i.status = "ready"
        self.call_soon(self._queue_finished, threading.current_thread())

    def _pause(self):
        """Wait a bit before the next download, so the site (YouTube, X, Instagram) doesn't take us for a bot. False: there's none, or
        cancelled."""
        end, shown = time.monotonic() + random.uniform(*PAUSE), None
        while True:
            with self.lock:
                it = self._next_queued()
            if it is None or self.cancel_flag.is_set():
                return False
            left = end - time.monotonic()
            if left <= 0:
                return True
            if (it, int(left)) != shown:
                shown = (it, int(left))
                site = E.site_name(E.site_of(it.url)) or "the site"
                self.call_soon(self._waiting, it, f"Waiting {int(left) + 1} s, to go easy on {site}")
            time.sleep(0.1)

    def _waiting(self, it, text):
        if it.status == "queued":
            self.update_item(it, None, None, text)

    def _download_one(self, it):
        s = it.settings.copy()
        outdir = self.outdir
        if it.work_outdir and os.path.normcase(os.path.normpath(it.work_outdir)) != os.path.normcase(
                os.path.normpath(outdir)):
            E.remove_work_dir(it.work_outdir, it.uid)  # (the save folder changed: it starts over in the new one)
        it.work_outdir = outdir
        # a name of only spaces or dots is no name: the title is used, as the card says
        name = N.check(it.filename if (it.filename or "").strip(" .") else (it.title or "video"),
                       max_len=N.room(outdir))[0]
        started = time.time()
        last = [0.0]
        both = s.mode == "Video + audio"
        self.call_soon(self._started, it, s)

        def progress(d):
            if self.cancel_flag.is_set():
                raise E.DownloadCancelled("Cancelled")
            if d["status"] != "downloading":
                return
            now = time.time()
            if now - last[0] < 0.15:
                return
            last[0] = now
            done = d.get("downloaded_bytes") or 0
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            frac = done / total if total else None
            stream = ""
            if both:
                stream = "Audio · " if (d.get("info_dict") or {}).get("vcodec") == "none" else "Video · "
            parts = [f"{E.fmt_bytes(done)} of {E.fmt_bytes(total)}" if total else E.fmt_bytes(done)]
            if d.get("speed"):
                parts.append(f"{E.fmt_bytes(d['speed'])}/s")
            if d.get("eta") is not None:
                parts.append(f"{E.fmt_duration(d['eta']) or '0:00'} left")
            pct = f"{frac * 100:.0f}%" if frac is not None else ""
            self.call_soon(self._progress, it, frac, stream + "  ·  ".join(parts), pct)

        def postproc(d):
            if d["status"] != "started":
                return
            label = {"Merger": "Merging video and audio…", "ExtractAudio": "Converting audio…",
                     "VideoRemuxer": "Changing container…", "EmbedThumbnail": "Adding cover art…",
                     "Metadata": "Writing tags…", "SourceTags": "Writing tags…",
                     "VideoThumb": "Adding thumbnail…", "Cut": "Cutting…",
                     "ToVP9": "Converting to WebM…", "Subs": "Adding subtitles…"}.get(d.get("postprocessor"))
            if label:
                self.call_soon(self._processing, it, label)

        try:
            if not it.info.full:  # from a playlist: read it now
                self.call_soon(self._reading, it)
                info = E.fetch_video(it.info.url, self.cancel_flag.is_set)
                s.quality = pick_quality(s.quality, info.heights)
                self.call_soon(self._info_known, it, info)
            fetched = E.fetch(it.info.url, s, outdir, it.uid, progress, postproc, cut=it.cut,
                              cancelled=self.cancel_flag.is_set)
        except E.DownloadCancelled:
            self.call_soon(self._finished, it, "cancelled", None, CANCELLED)
        except Exception as ex:
            block = E.block_reason(ex)
            if block:  # that site's other cards wait too; the other sites' go on
                with self.lock:
                    self.blocked_sites[E.limit_key(it.url)] = block
                self.call_soon(self._blocked, it, block)
            else:
                self.call_soon(self._finished, it, "failed", None, E.clean_error(ex))
        else:
            self.call_soon(self._processing, it, "Waiting to process…", 0.0)
            return it, fetched, name, postproc, started
        return None

    def _process_work(self, jobs):
        """The second worker: finishes the downloaded videos one by one, in the order they were downloaded."""
        while True:
            job = jobs.get()
            if job is None:
                return
            it, fetched, name, postproc, started = job
            if self.cancel_flag.is_set():  # its download is kept: Retry only processes it
                self.call_soon(self._finished, it, "cancelled", None, CANCELLED)
                continue
            self.call_soon(self._processing, it, "Processing…", 0.0)
            try:
                path = E.finish(fetched, name, postproc,
                                cut_progress=lambda f, label="Cutting…": self.call_soon(self._cut_progress, it, f,
                                                                                       label),
                                cancelled=self.cancel_flag.is_set)
            except E.DownloadCancelled:
                self.call_soon(self._finished, it, "cancelled", None, CANCELLED_PROCESSING)
            except Exception as ex:
                self.call_soon(self._finished, it, "failed", None, E.clean_error(ex))
            else:
                self.call_soon(self._finished, it, "done", path, time.time() - started, fetched.notes)

    def _started(self, it, s):
        it.pill_text = None
        self.update_item(it, "downloading", 0.0, "Starting…")
        if s.mode == E.CHAPTERS_ONLY:
            self.log("info", f"Saving the chapters of {ellipsize(it.title, 60)}", "Text file")
        else:
            summary = (f"{s.audio_format}" if s.mode == "Audio only" else f"{s.quality} · {s.video_format}")
            self.log("info", f"Downloading {ellipsize(it.title, 60)}", f"{s.mode} · {summary}")
        self.refresh_queue_header()

    def _reading(self, it):
        if it.status == "downloading":
            self.update_item(it, None, 0.0, "Reading video info…")

    def _blocked(self, it, block):
        """YouTube refuses this computer: the video is fine as far as we know, it keeps its place."""
        it.pill_text = None
        self.update_item(it, "ready", 0.0, f"{block}. Wait a while, then download again.")
        self.refresh_queue_header()

    def _progress(self, it, frac, text, pct):
        if it.status != "downloading":
            return
        if frac is not None:
            it.frac = frac
        it.detail, it.pill_text = text, (pct or None)
        if it.card:
            it.card.update_progress()

    def _cut_progress(self, it, frac, label="Cutting…"):
        if it.status == "processing":
            it.frac, it.detail = frac, f"{label}  {frac * 100:.0f}%"
            if it.card:
                it.card.update_progress()

    def open_cutter(self, it):
        if it.info is None:
            return
        from .cutter import CutDialog

        open_one = self.cut_windows.get(id(it))
        if open_one is not None:  # (a double click: one window per card)
            try:
                if open_one.winfo_exists():
                    open_one.lift()
                    open_one.focus_force()
                    return
            except tk.TclError:
                pass
        win = CutDialog(self, it, self._cut_chosen)
        self.cut_windows[id(it)] = win
        win.bind("<Destroy>", lambda e, k=id(it), w=win: self.cut_windows.pop(k, None) if e.widget is w else None,
                 add="+")

    def choose_thumb(self, it):
        kinds = " ".join(f"*.{x}" for x in E.IMAGE_TYPES)
        path = filedialog.askopenfilename(parent=self.root, title="Choose a thumbnail",
                                          filetypes=[("Images", kinds), ("All files", "*.*")])
        if path:
            self.set_thumb(it, os.path.abspath(path))

    def set_thumb(self, it, path):
        if it not in self.items or it.status not in EDITABLE:  # started while the file window was open
            self.log("warn", f"Thumbnail not changed: {ellipsize(it.title, 60)}", "It's downloading already.")
            return
        if path:
            try:
                E.check_image(path)
            except E.BadImage:
                ChoiceDialog.ask(self.root, "This image can't be used",
                                 f"{os.path.basename(path)} isn't a picture this app can read. JPG, PNG, WebP, AVIF, "
                                 "BMP, GIF and TIFF work.", [("OK", None, "primary")])
                return
            self.queue.forget_thumb(path)
        it.settings.thumb = path
        if it.card:
            it.card.render()
        self.log("info", f"{'Custom thumbnail set' if path else 'Custom thumbnail removed'}: {ellipsize(it.title, 60)}",
                 os.path.basename(path))

    def _cut_chosen(self, it, cut):
        if not self.can_edit(it, "Cut"):
            return
        had = it.cut
        it.cut = cut
        if it.card:
            it.card.render()
        if cut is None:
            if had is not None:
                self.log("info", f"Cut removed: {ellipsize(it.title, 60)}")
        else:
            self.log("info", f"Cut set: {ellipsize(it.title, 60)}", cut.describe())

    def _processing(self, it, label, frac=1.0):
        self.update_item(it, "processing", frac, label)

    def _finished(self, it, status, path, extra, notes=None):
        """notes: what went wrong with the subtitles while the file itself was saved."""
        if status == "done":
            it.path = path
            size = os.path.getsize(path) if path and os.path.exists(path) else 0
            secs = int(extra)
            text = f"Saved as {os.path.basename(path)}  ·  {E.fmt_bytes(size)}  ·  {secs // 60}:{secs % 60:02d}"
            if notes:
                langs = ", ".join(n.split(":")[0].upper() for n in notes)
                text += f"  ·  ⚠ without {langs} subtitles (see the log)"
            self.update_item(it, "done", 1.0, text)
            self.log("ok", f"Done: {ellipsize(it.title, 60)}", f"{os.path.basename(path)} · {E.fmt_bytes(size)}")
            for n in notes or []:
                lang, _, why = n.partition(": ")
                self.log("warn", f"No {lang} subtitles: {ellipsize(it.title, 50)}", why)
        else:
            it.error = extra
            self.update_item(it, status, None, extra)
            if status == "failed":
                self.log("error", f"Failed: {ellipsize(it.title, 60)}", extra)
            else:
                self.log("warn", f"Cancelled: {ellipsize(it.title, 60)}")
        self.refresh_queue_header()
        self.schedule_names()

    def _queue_finished(self, thread=None):
        if thread is not None and self.runner is not thread:
            return  # (a new run started meanwhile: it's that one's)
        for it in self.items:
            if it.status == "ready" and it.info and (it.detail.startswith("Waiting") or it.detail == "Next"):
                self.update_item(it, "ready", 0.0, "")
        mine = [i for i in self.items if id(i) in self.run_items]  # (this run's, not earlier ones')
        done = sum(1 for i in mine if i.status == "done")
        failed = sum(1 for i in mine if i.status == "failed")
        self.runner = None
        self.refresh_queue_header()
        for site, block in self.blocked_sites.items():
            left = sum(1 for i in self.items if i.status == "ready" and E.limit_key(i.url) == site)
            self.log("warn", "Stopped for now", f"{block}. Wait a while (up to an hour or more), then press "
                                                f"Download all: {left} video{'s' if left != 1 else ''} waiting")
        if failed:
            self.log("warn", "Queue finished", f"{done} done, {failed} failed")
        elif not self.cancel_flag.is_set() and (done or not self.blocked_sites):
            self.log("ok", "All downloads finished", f"{done} saved in {self.short_outdir()}")

    # ---- activity log -----------------------------------------------------------------------------
    def log(self, level, message, detail=""):
        stamp = time.strftime("%H:%M:%S")
        self.log_lines.append(f"{stamp}  {message}" + (f" — {detail}" if detail else ""))
        box = self.log_box
        box.configure(state="normal")
        box.insert("end", f"{stamp}   ", "time")
        box.insert("end", "●  ", level)
        box.insert("end", message, "msg")
        if detail:
            box.insert("end", f"   {detail}", "detail")
        box.insert("end", "\n")
        box.see("end")
        box.configure(state="disabled")
        n = len(self.log_lines)
        self.log_count.configure(text=f"{n} entr{'y' if n == 1 else 'ies'}")

    def toggle_log(self):
        self.log_open.set(not self.log_open.get())
        self.apply_log_visibility()

    def apply_log_visibility(self):
        if self.log_open.get():
            self.log_box.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 14))
            self.log_toggle.configure(text="▾  Activity")
        else:
            self.log_box.grid_remove()
            self.log_toggle.configure(text="▸  Activity")
        self.save()

    def _log_drag_start(self, e):
        if not self.log_open.get():
            self.log_open.set(True)
            self.apply_log_visibility()
        self._log_drag_from = (e.y_root, self.log_height)

    def _log_drag(self, e):
        y0, h0 = self._log_drag_from
        scale = ctk.ScalingTracker.get_widget_scaling(self.log_box)
        room = self.main.winfo_height() / scale - 420  # keep room for the add bar and at least a card
        self.set_log_height(min(h0 + (y0 - e.y_root) / scale, max(60, room)), save=False)

    def set_log_height(self, h, save=True):
        self.log_height = int(max(60, min(h, 900)))
        self.log_box.configure(height=self.log_height)
        if save:
            self.save()

    def copy_log(self):
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(self.log_lines))
        self.log("info", "Log copied to the clipboard")

    def clear_log(self):
        self.log_lines.clear()
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")
        self.log_count.configure(text="")

    # ---- misc ------------------------------------------------------------------------------------
    def copy_text(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)

    def show_guide(self):
        from .help import GuideWindow

        GuideWindow(self.root)

    def open_settings_folder(self):
        os.makedirs(SETTINGS_DIR, exist_ok=True)
        os.startfile(SETTINGS_DIR)

    def _placeholder(self):
        return (f"Paste a link: YouTube (a video, a playlist or a channel), {E.site_name('x')}, Instagram, TikTok, "
                "SoundCloud, Spotify, Twitch…")

    def apply_x_name(self):
        """View > Twitter bird and name for X posts was toggled."""
        E.twitter_name = self.x_bird.get()
        self._show_x_name()
        self.queue.schedule()  # the cards' badges
        self.save()

    def _show_x_name(self):
        """The texts that name X: "Twitter" instead while the option is on."""
        x = E.site_name("x")
        self.tagline.configure(text=f"Videos from YouTube, {x}, Instagram, TikTok, SoundCloud, Spotify and more: "
                                    "paste links, tune each video, download."
                               if not self.private else
                               "Private window: its videos and settings are not kept after it's closed.")
        self.signins_entry["label"] = "Sign-ins…"
        self.link_entry.configure(placeholder_text=self._placeholder())
        self.d_site.set_values([(k, E.defaults_name(k)) for k in DEFAULT_SITES], self.defaults_site)
        self.refresh_default_fields()  # (the Apply button names the site)

    def about(self):
        where = os.path.dirname(os.path.dirname(yt_dlp.__file__))
        source = "the yt-dlp file next to the app" if os.path.isfile(where) else where
        ChoiceDialog.ask(self.root, f"{APP_NAME} v{VERSION}",
                         f"Downloads videos from YouTube, {'Twitter (X)' if E.twitter_name else 'X (Twitter)'}, "
                         "Instagram, TikTok, Facebook, SoundCloud, Twitch, Dailymotion, Niconico and other sites, "
                         "and Spotify tracks (found on YouTube).\n\n"
                         f"yt-dlp {yt_dlp.version.__version__}  ({source})\n"
                         f"ffmpeg: {'built in' if E.find_ffmpeg() else 'not found'}\n"
                         f"QuickJS: {'built in, used when YouTube needs it' if E.find_quickjs() else 'not found'}\n"
                         f"deno: {'next to the app, used instead of QuickJS' if E.find_deno() else 'not installed (optional, quicker than QuickJS)'}\n\n"
                         "When downloads stop working, use Help > Update yt-dlp.",
                         [("Close", None, "primary")], width=480)

    # ---- updating yt-dlp ---------------------------------------------------------------------------
    def update_ytdlp(self):
        if self.runner and self.runner.is_alive():
            return
        current = yt_dlp.version.__version__
        self.log("info", "Checking for a newer yt-dlp…", f"installed: {current}")

        def work():
            try:
                latest = ytdlp_loader.latest_version()
            except Exception as ex:
                self.call_soon(self.log, "error", "Couldn't check for updates", str(ex))
                return
            self.call_soon(self._ytdlp_checked, current, latest)
        threading.Thread(target=work, daemon=True).start()

    def _ytdlp_checked(self, current, latest):
        if ytdlp_loader.version_key(latest) <= ytdlp_loader.version_key(current):
            self.log("ok", "yt-dlp is up to date", current)
            ChoiceDialog.ask(self.root, "yt-dlp is up to date", f"You have the newest version ({current}).",
                             [("OK", None, "primary")])
            return
        choice = ChoiceDialog.ask(self.root, "Update yt-dlp?",
                                  f"Version {latest} is available (you have {current}). It's downloaded from "
                                  "the official yt-dlp releases on GitHub and checked before it's used. The app "
                                  "restarts to switch to it.",
                                  [("Not now", None, "ghost"), ("Update", "go", "primary")], width=480)
        if choice != "go":
            return
        target = ytdlp_loader.pending_path()
        self.log("info", f"Downloading yt-dlp {latest}…")

        def work():
            last = [0.0]

            def progress(f):
                if f - last[0] >= 0.25:
                    last[0] = f
                    self.call_soon(self.log, "info", f"Downloading yt-dlp… {f * 100:.0f}%")
            try:
                ytdlp_loader.download(target, progress)
            except PermissionError:
                self.call_soon(self.log, "error", "Couldn't save the update",
                               f"No permission to write in {ytdlp_loader.app_dir()}. Move the app to a folder "
                               "you can write to (for example Documents) and try again.")
                return
            except Exception as ex:
                self.call_soon(self.log, "error", "yt-dlp update failed", str(ex))
                return
            self.call_soon(self._ytdlp_downloaded, latest)
        threading.Thread(target=work, daemon=True).start()

    def _ytdlp_downloaded(self, latest):
        self.log("ok", f"yt-dlp {latest} is ready", "it's used after a restart")
        kept = ("This private window's videos are not kept: Later lets you download them first." if self.private
                else "The queue is kept.")
        choice = ChoiceDialog.ask(self.root, "Restart to finish", f"yt-dlp {latest} is downloaded. Restart the app "
                                  f"now to use it? {kept}",
                                  [("Later", None, "ghost"), ("Restart now", "go", "primary")], width=480)
        if choice == "go":
            self.on_close(ask=False, then=lambda: ytdlp_loader.restart(*(["--private"] if self.private else [])))

    # ---- deno (optional, for YouTube's JavaScript checks) ----------------------------------------------------------
    DENO_USE = ("When YouTube holds back a video's formats, the app reads it again and solves YouTube's JavaScript "
                "checks, with the QuickJS built into the app or, about three times as quick, with deno. Most videos "
                "need neither.")

    def download_deno(self):
        if getattr(self, "_deno_busy", False):
            return
        self._deno_busy = True
        self.log("info", "Checking deno…")

        def work():
            installed = deno_loader.installed_version()
            try:
                latest = deno_loader.latest_version()
            except Exception as ex:
                latest = None
                self.call_soon(self.log, "error", "Couldn't check for deno's newest version", str(ex))
            self.call_soon(self._deno_checked, installed, latest)
        threading.Thread(target=work, daemon=True).start()

    def _deno_checked(self, installed, latest):
        self._deno_busy = False
        remove = ("Remove deno", "remove", "ghost")
        if installed and (not latest or deno_loader.version_key(latest) <= deno_loader.version_key(installed)):
            self.log("ok", "deno is up to date" if latest else "deno is installed", installed)
            choice = ChoiceDialog.ask(self.root, "deno is up to date" if latest else "deno is installed",
                                      f"You have deno {installed} next to the app. {self.DENO_USE}",
                                      [remove, ("OK", None, "primary")], width=480)
        elif installed:
            choice = ChoiceDialog.ask(self.root, "Update deno?",
                                      f"Version {latest} is available (you have {installed}). It's downloaded from "
                                      "Deno's official releases on GitHub (about 45 MB) and checked before it's used.",
                                      [remove, ("Not now", None, "ghost"), ("Update", "go", "primary")], width=480)
        elif latest:
            choice = ChoiceDialog.ask(self.root, "Download deno?",
                                      f"{self.DENO_USE} deno {latest} is downloaded from Deno's official releases on "
                                      "GitHub (about 45 MB; 100 MB next to the app) and checked before it's used.",
                                      [("Not now", None, "ghost"), ("Download", "go", "primary")], width=480)
        else:
            return  # (offline, and nothing to update or remove: the log says why)
        if choice == "go":
            self._deno_download(latest)
        elif choice == "remove":
            self._deno_remove()

    def _deno_download(self, latest):
        self._deno_busy = True
        self.log("info", f"Downloading deno {latest}…")

        def work():
            last = [0.0]

            def progress(f):
                if f - last[0] >= 0.25:
                    last[0] = f
                    self.call_soon(self.log, "info", f"Downloading deno… {f * 100:.0f}%")
            try:
                version = deno_loader.download(progress)
            except PermissionError:
                self.call_soon(self.log, "error", "Couldn't save deno",
                               f"No permission to write in {ytdlp_loader.app_dir()}. Move the app to a folder "
                               "you can write to (for example Documents) and try again.")
            except Exception as ex:
                self.call_soon(self.log, "error", "deno download failed", str(ex))
            else:
                self.call_soon(self.log, "ok", f"deno {version} is ready",
                               "used for the videos YouTube holds formats back on")
            finally:
                self.call_soon(setattr, self, "_deno_busy", False)
        threading.Thread(target=work, daemon=True).start()

    def _deno_remove(self):
        try:
            deno_loader.remove()
        except PermissionError:
            self.log("error", "Couldn't remove deno", "It's checking a video right now: try again in a moment.")
            return
        except OSError as ex:
            self.log("error", "Couldn't remove deno", str(ex))
            return
        self.log("ok", "deno removed", "Help > Download deno brings it back")

    def save(self):
        if not hasattr(self, "site_defaults") or self.private:
            return

        def plain(st):
            return {k: v for k, v in st.__dict__.items() if k != "audio_lang"}
        save_settings({
            "defaults": plain(self.site_defaults["youtube"]),  # (where earlier versions keep their one set)
            "site_defaults": {site: plain(self.site_defaults[site]) for site in DEFAULT_SITES[1:]},
            "defaults_site": self.defaults_site,
            "outdir": self.outdir,
            "logins": dict(E.logins),
            "dark": self.dark.get(),
            "log_open": self.log_open.get(),
            "x_bird": self.x_bird.get(),
            "log_height": getattr(self, "log_height", 118),
            "preview_volume": getattr(self, "preview_volume", 80),
            "preview_loop": getattr(self, "preview_loop", False),
        })

    def _remove_work_dir_now(self, it):
        """Delete a card's partial download, trying again for a moment while a file in it is still held."""
        folder = os.path.join(it.work_outdir or self.outdir, f".ytdl-{it.uid}")
        for _ in range(10):
            E.remove_work_dir(it.work_outdir or self.outdir, it.uid)
            if not os.path.exists(folder):
                return
            time.sleep(0.3)

    def _forget_previews(self):
        """A private window's Cut previews (copies of the videos in the temp folder) go with it."""
        try:
            from . import media

            media.forget_preview_copies([it.url for it in self.items] + [it.info.url for it in self.items if it.info])
        except Exception:
            pass

    def _confirm_close(self):
        """Warn about videos still to download. True to close."""
        n = sum(1 for it in self.items if it.status in PENDING)
        running = bool(self.runner and self.runner.is_alive())
        if not n:
            return True
        what = "1 video is" if n == 1 else f"{n} videos are"
        if self.private:
            text = (f"This is a private window: {'it is' if n == 1 else 'they are'} not kept, and partly downloaded "
                    "files are deleted.")
        else:
            text = f"{'It is' if n == 1 else 'They are'} kept and will be here the next time you open the app."
            if running:
                text += " The download in progress stops, and can continue from there."
        return ChoiceDialog.ask(self.root, f"{what} still to download", text,
                                [("Keep downloading" if running else "Stay here", None, "ghost"),
                                 ("Close", "close", "primary")], width=480) == "close"

    def on_close(self, ask=True, then=None):
        if self.closing or getattr(self, "_asking_close", False):
            return
        if ask:
            self._asking_close = True
            try:
                if not self._confirm_close():
                    return
            finally:
                self._asking_close = False
        self.closing = True
        self.save()  # the window's place and size, before it's hidden
        for win in list(self.cut_windows.values()):  # (they stop their players and preview downloads)
            try:
                win.close()
            except Exception:
                pass
        active = [(it, it.status) for it in self.items if it.status in ("downloading", "processing")]
        if self.runner and self.runner.is_alive():
            self.cancel_flag.set()
            self.root.withdraw()
            self.runner.join(4)  # let it stop properly, or finish if it was about to
        if self.private and self.runner and self.runner.is_alive():
            # a converter that doesn't watch Cancel still holds its files: stopped first, so they can be deleted
            procs.stop_ffmpeg()
            self.runner.join(6)
        self._drain()
        for it, was in active:
            if it.status == "cancelled":
                it.detail = it.error = STOPPED if was == "downloading" else STOPPED_PROCESSING
        if self.private:  # nothing can continue them
            for it in self.items:
                if it.status in PENDING:
                    self._remove_work_dir_now(it)
            self._forget_previews()
        while not self.store.save(self.items):
            self.root.deiconify()
            choice = ChoiceDialog.ask(self.root, "The queue couldn't be saved",
                                      f"Writing to {self.store.folder} failed. If you close now, the videos still to "
                                      "download are forgotten.",
                                      [("Stay here", None, "ghost"), ("Try again", "again", "primary"),
                                       ("Close anyway", "close", "ghost")], width=520)
            if choice == "close":
                break
            if choice != "again":
                self.closing = False
                self.root.after(5000, self._autosave)
                self._load([])  # go on loading
                return
        self.store.release()
        self.thumbs.shutdown()
        # yt-dlp's converters (MP3, FLAC, merging) don't watch Cancel: their ffmpeg would go on after the app is gone
        procs.stop_ffmpeg()
        try:
            from . import media

            media.sweep_temp(final=True)  # (this run's own preview files)
        except Exception:
            pass
        self.root.destroy()
        if then:
            then()


def run(private=False):
    from .screen_moves import install as hold_rescale_while_dragged
    hold_rescale_while_dragged()   # before the first window: CustomTkinter's scaling check (see screen_moves)
    ctk.set_default_color_theme("blue")
    root = ctk.CTk()
    from .resize_freeze import install as freeze_layout_while_resized
    freeze_layout_while_resized(root)   # every window: laid out once when a resize by hand ends, not per pixel
    from .opening_window import close_when_shown
    try:
        App(root, private)
    finally:
        close_when_shown(root)   # the "Opening…" window goes once this one is on screen (at once if App failed)
    root.mainloop()


__all__ = ["run", "App"]
