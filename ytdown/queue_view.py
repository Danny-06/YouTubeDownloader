"""The queue: items (plain data) and a list that draws them on one canvas.

Cards are drawn (rectangles, text, images) instead of being built from widgets, so scrolling only
redraws a few hundred canvas items: no widgets move, nothing tears or overlaps, and a queue of
thousands scrolls as smoothly as the playlist window. Real widgets appear only where needed: a text
field over the name while you edit it, and the themed popup menus of the dropdowns.
"""

import os
import re
import subprocess
import time
import tkinter as tk
import tkinter.font as tkfont
import uuid
import webbrowser
from collections import OrderedDict

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageTk

from . import engine as E
from . import theme as T
from .subtitles import subtitles_toggle
from .widgets import PopupMenu, draw_icon, place_cursor, site_badge

THUMB = (128, 72)
NAME_MIN = 150  # narrowest name field before the card's buttons show just their icons
CARD_H = 122  # logical px; every card has the same height so positions are simple arithmetic
GAP = 8
MODE_ICONS = {"Video + audio": ("film", "note"), "Video only": ("film",), "Audio only": ("note",),
              E.CHAPTERS_ONLY: ("list",)}  # what you get
EDITABLE = ("ready", "queued", "failed", "cancelled")


def ellipsize(text, n):
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _round_rect(c, x0, y0, x1, y1, r, **kw):
    r = max(0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
           x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return c.create_polygon(pts, smooth=True, **kw)


class Item:
    def __init__(self, url, title="", channel="", duration=0, video_id=""):
        self.uid = uuid.uuid4().hex[:12]  # also names its work folder, so it must stay unique between runs
        self.url, self.title, self.channel, self.duration, self.video_id = url, title, channel, duration, video_id
        self.info = None
        self.settings = None
        self.filename = E.safe_filename(title) if title else ""
        self.status = "fetching"
        self.error = ""
        self.path = None
        self.frac = 0.0  # progress 0..1
        self.detail = ""  # progress / result text shown on the info line
        self.pill_text = None
        self.name_problems = []  # why the saved name will differ from what's typed (see names.plan)
        self.final_name = ""  # name.ext it will really be saved as
        self.reviewing = False  # part of the "name problems" view the user asked to fix by hand
        self.cut = None  # engine.Cut: keep only part of the video
        self.work_outdir = ""  # the save folder its download started in (where its partial download is kept)
        self.stream = None  # (an imported row: its stream link's key and Referer, see queue_store.from_dict)
        self.card = None  # a CardHandle while the item is on screen
        self.name_undo = []  # earlier names, for Ctrl+Z in the name field
        self.name_redo = []

    @property
    def thumb_url(self):
        if self.settings is not None and self.settings.thumb:
            return self.settings.thumb
        if self.info is not None and self.info.thumb_url:
            return self.info.thumb_url
        if self.video_id and E.site_of(self.url) == "youtube":
            return f"https://i.ytimg.com/vi/{self.video_id}/mqdefault.jpg"
        return None

    def base_meta(self):
        if self.status in ("unavailable", "blocked"):
            return self.error
        if self.info is None:
            return "Fetching video info…"
        meta = " · ".join(x for x in (self.info.channel, E.fmt_duration(self.info.duration)) if x)
        if len(self.info.audio_tracks) > 1:
            meta += f" · {len(self.info.audio_tracks)} audio languages"
        if self.info.subtitles:
            k = len(self.info.subtitles)
            meta += f" · subtitles in {k} language{'s' if k != 1 else ''}"
        n = self.info.chapters
        if n:
            meta += f" · {n} chapter{'s' if n != 1 else ''}"
        elif n == 0 and self.settings is not None and self.settings.mode == E.CHAPTERS_ONLY:
            meta += " · no chapters"
        if self.cut is not None:
            meta += f" · ✂ {self.cut.describe()}"
        if self.settings is not None and self.settings.thumb:
            meta += " · custom thumbnail"
            if not E.holds_thumb(self.settings):
                meta += f" ({self.settings.audio_format if self.settings.mode == 'Audio only' else 'WebM'} can't hold it)"
        return meta


class CardHandle:
    """What the app calls when an on-screen item changes; every change just redraws that card."""

    def __init__(self, queue, item):
        self.queue, self.item = queue, item

    def _refresh(self):
        self.queue.refresh(self.item)

    render = render_status = refresh_controls = update_progress = render_name_hint = _refresh


def controls_for(it):
    """The dropdowns a card shows: (key, width, values, current, enabled, prefix)."""
    s, info = it.settings, it.info
    if s is None:
        return []
    ok = info is not None and it.status in EDITABLE
    audio = s.mode == "Audio only"
    if info is not None and info.gif:
        modes = ["Video only"]  # an X GIF has no sound
    else:  # (posts: no Chapters only; SoundCloud: Audio only)
        modes = E.site_modes(E.site_of(it.url))
    out = [("mode", 124, modes, s.mode, ok, "")]
    if s.mode == E.CHAPTERS_ONLY:
        out.append(("chformat", 210, E.CHAPTER_FORMATS, s.chapters_format, ok, ""))
        return out
    if audio:
        out.append(("aquality", 92, E.AUDIO_QUALITIES, s.audio_quality, ok and s.audio_format not in E.LOSSLESS, ""))
        out.append(("aformat", 84, E.AUDIO_FORMATS, s.audio_format, ok, ""))
        if s.audio_format in E.NO_COVER_FORMATS:
            out.append(("cover", 124, [("Off", "No cover (WAV)")], "Off", False, ""))
        else:
            own = [("Custom", "Custom cover" if s.thumb else "Custom image…")]
            out.append(("cover", 124, E.COVER_STYLES + own, "Custom" if s.thumb else s.cover, ok, ""))
    else:
        heights = ["Best"] + [f"{h}p" for h in (info.heights if info else [])]
        out.append(("quality", 92, heights, s.quality, ok, ""))
        out.append(("vformat", 140, E.VIDEO_FORMATS, s.video_format, ok, ""))
    tracks = info.audio_tracks if info else []
    if len(tracks) > 1 and s.mode != "Video only":
        out.append(("lang", 170 if audio else 196, tracks, s.audio_lang if s.audio_lang else tracks[0][0], ok,
                    "Audio: "))
    return out


def can_embed_chapters(s):
    return not (s.mode == "Audio only" and s.audio_format in E.NO_CHAPTER_FORMATS)


def chapters_label(s):
    """What the Chapters button says: chapters in the file, and the chapters file saved next to it."""
    inside = s.chapters and can_embed_chapters(s)
    ext = E.CHAPTER_EXT.get(s.chapters_file)
    if inside and ext:
        return f"Chapters + .{ext}"
    if ext:
        return f"Chapters .{ext}"
    return "Chapters" if inside else "No chapters"


def chapters_menu(s, changed, allowed=None):
    """The Chapters menu (cards and defaults): in the file or not, and a chapters file in one of the formats.
    changed() is called after a choice; allowed(): whether a choice may still be made (a card that started
    downloading while the menu was open keeps what it has)."""
    def pick(**kw):
        if allowed is not None and not allowed():
            return
        for k, v in kw.items():
            setattr(s, k, v)
        changed()

    embed = can_embed_chapters(s)
    entries = [
        {"label": "Chapters in the file" if embed else f"Chapters in the file ({s.audio_format} can't)",
         "checked": s.chapters and embed, "enabled": embed, "command": lambda: pick(chapters=True)},
        {"label": "No chapters in the file", "checked": not (s.chapters and embed), "enabled": embed,
         "command": lambda: pick(chapters=False)},
        None,
        {"label": "Don't save a chapters file", "checked": not s.chapters_file, "command": lambda: pick(chapters_file="")},
    ]
    for v, label in E.CHAPTER_FORMATS:
        entries.append({"label": f"Also save {label}",
                        "checked": s.chapters_file == v, "command": lambda v=v: pick(chapters_file=v)})
    return entries


def chapters_toggle(it):
    """The card's Chapters button: (label, highlighted, enabled), or None when it has none (chapters only)."""
    s, info = it.settings, it.info
    if s is None or s.mode == E.CHAPTERS_ONLY:
        return None
    ok = info is not None and it.status in EDITABLE
    if info is not None and info.chapters == 0:
        return "No chapters", False, False
    label = chapters_label(s)
    return label, label != "No chapters", ok


class VirtualQueue(tk.Frame):
    """Scrollable, canvas-drawn list of Items."""

    def __init__(self, master, app, empty_view=None):
        super().__init__(master, highlightthickness=0, bd=0)
        self.app = app
        self.filter = None  # predicate: show only matching items (the "name problems" view)
        self.rows = app.items
        self.offset = 0.0  # logical px scrolled from the top
        self.s = ctk.ScalingTracker.get_widget_scaling(app.root)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.bar = ctk.CTkScrollbar(self, command=self._on_bar, button_color=T.FIELD_HOVER,
                                    button_hover_color=T.BORDER_STRONG, fg_color="transparent")
        self.bar.grid(row=0, column=1, sticky="ns", padx=(6, 0))
        f = T.FAMILY
        self.f_title = tkfont.Font(family=f, size=-self.px(15), weight="bold")
        self.f_text = tkfont.Font(family=f, size=-self.px(13))
        self.f_index = tkfont.Font(family=f, size=-self.px(14), weight="bold")
        self.f_small = tkfont.Font(family=f, size=-self.px(12))
        self.f_pill = tkfont.Font(family=f, size=-self.px(12), weight="bold")
        self.photos = OrderedDict()  # thumb url -> PhotoImage (small LRU)
        self.hits = []  # (x0, y0, x1, y1, item, action, data) in canvas coordinates
        self.hover = None  # (item uid, action, data)
        self.visible_urls = set()
        self._fit_cache = {}
        self._icon_photos = {}
        self._pending = False
        self.editing = None  # item whose name is being edited
        self.entry_var = tk.StringVar()
        self.entry_var.trace_add("write", self._entry_written)
        self.entry = tk.Entry(self.canvas, textvariable=self.entry_var, relief="flat", bd=0, highlightthickness=0,
                              font=self.f_text)
        self.entry.bind("<Return>", lambda e: self.stop_editing())
        self.entry.bind("<Escape>", lambda e: self.stop_editing())
        self.entry.bind("<FocusOut>", lambda e: self.after_idle(self._focus_left))
        # one canvas item for good, only moved and hidden: recreating it takes the focus away from the box
        self.editor = self.canvas.create_window(0, 0, window=self.entry, anchor="w", state="hidden")
        for seq in ("<Control-z>", "<Control-Z>"):
            self.entry.bind(seq, lambda e: self._undo(e))
        for seq in ("<Control-y>", "<Control-Y>"):
            self.entry.bind(seq, lambda e: (self._redo(), "break")[1])
        self._last_edit = 0.0
        self._dd_open = None  # (item uid, key) of the card dropdown that is open
        self.canvas.bind("<Configure>", lambda e: self.layout())
        self.canvas.bind("<Motion>", self._motion)
        self.canvas.bind("<Leave>", lambda e: self._set_hover(None))
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Button-3>", self._context_menu)
        self.copied = None  # uid of the item whose link was just copied (its button shows a check mark)
        self._copied_job = None
        app.root.bind_all("<MouseWheel>", self._wheel, add="+")

    def px(self, v):
        return int(round(v * self.s))

    # ---- rows / scrolling ------------------------------------------------------------------
    def view_height(self):
        return max(1, self.canvas.winfo_height() / self.s)

    def total_height(self):
        return max(0, len(self.rows) * (CARD_H + GAP) - GAP)

    def schedule_layout(self):
        self.schedule()

    def schedule(self):
        if not self._pending:
            self._pending = True
            self.after_idle(self.layout)

    def _follow_scaling(self):
        """Moved to a screen with other display scaling (100 % / 125 %…): the cards are drawn at the new size, as
        the rest of the window is (screen_moves rescales the widgets)."""
        s = ctk.ScalingTracker.get_widget_scaling(self.app.root)
        if abs(s - self.s) < 1e-6:
            return
        self.s = s
        for font, size in ((self.f_title, 15), (self.f_text, 13), (self.f_index, 14), (self.f_small, 12),
                           (self.f_pill, 12)):
            font.configure(size=-self.px(size))
        self._fit_cache.clear()
        self._icon_photos.clear()
        self.photos.clear()  # (thumbnails are made at the card's pixel size)

    def layout(self):
        self._pending = False
        self._follow_scaling()
        self.rows = self.app.items if self.filter is None else [it for it in self.app.items if self.filter(it)]
        vh = self.view_height()
        total = self.total_height()
        self.offset = max(0.0, min(self.offset, max(0.0, total - vh)))
        self.bar.set(0, 1) if total <= vh else self.bar.set(self.offset / total, (self.offset + vh) / total)
        self.redraw()

    def refresh(self, it):
        if it.card is not None:
            self.schedule()

    def set_filter(self, predicate):
        self.filter = predicate
        self.offset = 0.0
        self.layout()

    def scroll_to(self, offset):
        PopupMenu.close_current()
        self.offset = offset
        self.layout()

    def _on_bar(self, *args):
        total, vh = self.total_height(), self.view_height()
        if args[0] == "moveto":
            self.scroll_to(float(args[1]) * total)
        elif args[0] == "scroll":
            amount = int(args[1]) * (vh * 0.9 if args[2] == "pages" else 60)
            self.scroll_to(self.offset + amount)

    def _wheel(self, event):
        try:
            w = self.winfo_containing(event.x_root, event.y_root)
        except (KeyError, tk.TclError):
            return
        if w is None or not str(w).startswith(str(self)):
            return
        self.scroll_to(self.offset - event.delta / 120 * 70)

    # ---- drawing ---------------------------------------------------------------------------
    def colors(self):
        names = dict(bg=T.BG, card=T.SURFACE, border=T.BORDER, field=T.FIELD, field_hover=T.FIELD_HOVER,
                     text=T.TEXT, muted=T.MUTED, faint=T.FAINT, accent=T.ACCENT, accent_bg=T.ACCENT_BG,
                     accent_text=T.ACCENT_TEXT, success=T.SUCCESS, warn=T.WARN, error=T.ERROR,
                     error_bg=T.ERROR_BG, strong=T.BORDER_STRONG)
        return {k: T.pick(v) for k, v in names.items()}

    def fit(self, text, font, width):
        key = (text, str(font), int(width))
        hit = self._fit_cache.get(key)
        if hit is not None:
            return hit
        if width <= 0:
            out = ""
        elif font.measure(text) <= width:
            out = text
        else:
            lo, hi = 0, len(text)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if font.measure(text[:mid] + "…") <= width:
                    lo = mid
                else:
                    hi = mid - 1
            out = text[:lo].rstrip() + "…"
        if len(self._fit_cache) > 4000:
            self._fit_cache.clear()
        self._fit_cache[key] = out
        return out

    def redraw(self):
        c = self.canvas
        col = self.c = self.colors()
        c.configure(bg=col["bg"])
        self.configure(bg=col["bg"])
        c.delete("draw")
        self.hits = []
        w = c.winfo_width()
        step = CARD_H + GAP
        on_screen = set()
        if not self.rows:
            self._draw_empty(w)
        else:
            vh = self.view_height()
            first = int(self.offset // step)
            last = min(len(self.rows), int((self.offset + vh) // step) + 1)
            self.visible_urls = set()
            # numbers count the whole queue, also while only some videos are shown
            number = None if self.filter is None else {id(x): n for n, x in enumerate(self.app.items, 1)}
            for k in range(first, last):
                it = self.rows[k]
                n = k + 1 if number is None else number.get(id(it), k + 1)
                on_screen.add(id(it))
                if it.card is None:
                    it.card = CardHandle(self, it)
                self._draw_card(it, self.px(k * step - self.offset), w, n)
        for it in self.app.items:
            if it.card is not None and id(it) not in on_screen:
                it.card = None
        self._place_editor(on_screen)

    def _draw_empty(self, w):
        c, col, p = self.canvas, self.c, self.px
        _round_rect(c, 1, 1, w - 1, p(220), p(14), fill=col["card"], outline=col["border"], tags="draw")
        c.create_text(w / 2, p(80), text="Nothing in the queue yet", font=self.f_title, fill=col["text"],
                      tags="draw")
        c.create_text(w / 2, p(118), text="Paste a video or playlist link above.\nEach video gets its own name, "
                                          "quality and format.", font=self.f_text, fill=col["muted"],
                      justify="center", tags="draw")

    def _hit(self, box, it, action, data=None):
        self.hits.append((*box, it, action, data))

    def _is_hover(self, it, action, data=None):
        return self.hover == (it.uid, action, data)

    def _button(self, x1, y, w, h, label, it, action, kind="secondary", enabled=True, icon=None):
        """Draws a button whose right edge is x1; returns its left edge."""
        c, col, p = self.canvas, self.c, self.px
        x0 = x1 - w
        hot = enabled and self._is_hover(it, action)
        if kind == "secondary":
            fill, fg = (col["field_hover"] if hot else col["field"]), col["text"]
        elif kind == "accent":
            fill, fg = col["accent_bg"], col["accent_text"]
        else:  # ghost
            fill, fg = (col["field"] if hot else ""), col["muted"]
        if not enabled:
            fg = col["faint"]
        if fill:
            _round_rect(c, x0, y, x1, y + h, p(8), fill=fill, outline="", tags="draw")
        if icon:
            isz, gap = p(15), (p(6) if label else 0)
            group = isz + gap + self.f_text.measure(label)
            gx = (x0 + x1) / 2 - group / 2
            c.create_image(gx + isz / 2, y + h / 2, image=self._icon_photo(icon, isz, fg), tags="draw")
            c.create_text(gx + isz + gap, y + h / 2, text=label, font=self.f_text, fill=fg, anchor="w", tags="draw")
        else:
            c.create_text((x0 + x1) / 2, y + h / 2, text=label, font=self.f_text, fill=fg, tags="draw")
        if enabled:
            self._hit((x0, y, x1, y + h), it, action)
        return x0

    def _icon_photo(self, name, px, color):
        key = (name, px, color)
        photo = self._icon_photos.get(key)
        if photo is None:
            photo = self._icon_photos[key] = ImageTk.PhotoImage(draw_icon(name, px, color), master=self.canvas)
        return photo

    def _site_photo(self, site):
        bird = site == "x" and self.app.x_bird.get()  # View > Twitter bird for X posts
        key = ("site", site, self.px(20), bird)
        if key not in self._icon_photos:
            img = site_badge(site, self.px(20), bird)
            self._icon_photos[key] = ImageTk.PhotoImage(img, master=self.canvas) if img else None
        return self._icon_photos[key]

    def _mode_badge(self, mode):
        """What the download will contain."""
        return self._badge(MODE_ICONS.get(mode, ()))

    def _badge(self, names):
        """A dark tile with white icons (readable on any thumbnail)."""
        key = ("badge", names)
        photo = self._icon_photos.get(key)
        if photo is None:
            isz, pad, gap = self.px(16), self.px(6), self.px(5)
            w, h = len(names) * isz + (len(names) - 1) * gap + 2 * pad, isz + 2 * self.px(4)
            tile = Image.new("RGBA", (w * 4, h * 4), (0, 0, 0, 0))
            ImageDraw.Draw(tile).rounded_rectangle([0, 0, w * 4 - 1, h * 4 - 1], radius=self.px(6) * 4,
                                                   fill=(12, 13, 18, 215))
            tile = tile.resize((w, h), Image.LANCZOS)
            for k, name in enumerate(names):
                icon = draw_icon(name, isz, "#ffffff")
                tile.alpha_composite(icon, (pad + k * (isz + gap), (h - isz) // 2))
            photo = self._icon_photos[key] = ImageTk.PhotoImage(tile, master=self.canvas)
        return photo

    def _trash_button(self, x1, y, size, it, enabled=True):
        """Remove-from-queue button: a trash can on a visible tile, red on hover. Returns its left edge."""
        c, col, p = self.canvas, self.c, self.px
        x0 = x1 - size
        hot = enabled and self._is_hover(it, "remove")
        if not enabled:
            fill, fg = "", col["faint"]
        elif hot:
            fill, fg = col["error_bg"], col["error"]
        else:
            fill, fg = col["field"], col["text"]
        if fill:
            _round_rect(c, x0, y, x1, y + size, p(8), fill=fill, outline="", tags="draw")
        c.create_image((x0 + x1) / 2, y + size / 2, image=self._icon_photo("trash", p(18), fg), tags="draw")
        if enabled:
            self._hit((x0, y, x1, y + size), it, "remove")
        return x0

    def _link_button(self, x1, y, size, it):
        """Copy-link button, on every card whatever its status. Returns its left edge."""
        c, col, p = self.canvas, self.c, self.px
        x0 = x1 - size
        copied = self.copied == it.uid
        _round_rect(c, x0, y, x1, y + size, p(8), outline="", tags="draw",
                    fill=col["field_hover"] if self._is_hover(it, "link") else col["field"])
        photo = self._icon_photo("check" if copied else "link", p(18), col["success"] if copied else col["text"])
        c.create_image((x0 + x1) / 2, y + size / 2, image=photo, tags="draw")
        self._hit((x0, y, x1, y + size), it, "link")
        return x0

    def copy_link(self, it):
        self.app.copy_text(it.url)
        self.copied = it.uid
        if self._copied_job:
            self.after_cancel(self._copied_job)
        self._copied_job = self.after(1500, self._copied_over)
        self.schedule()

    def _copied_over(self):
        self._copied_job = None
        self.copied = None
        self.schedule()

    def _context_menu(self, e):
        y = e.y / self.s + self.offset
        k = int(y // (CARD_H + GAP))
        if not (0 <= k < len(self.rows)) or y - k * (CARD_H + GAP) > CARD_H:
            return
        it = self.rows[k]
        self.stop_editing()
        title = (it.info.title if it.info else "") or it.title
        channel = (it.info.channel if it.info else "") or it.channel
        rows = []
        if it.info is not None and it.status in ("ready", "failed", "cancelled", "queued"):
            running = self.app.runner is not None and self.app.runner.is_alive()
            first = self.app.first_up[:1] == [it]
            if not (it.status == "queued" and (first or not running)):
                rows += [{"label": "Download next" if running else "Download now",
                          "command": lambda: self.after(10, lambda: self.app.download_now(it))}, None]
        rows.append({"label": "Copy link", "command": lambda: self.copy_link(it)})
        if title:
            rows.append({"label": "Copy title", "command": lambda: self.copy_text("Title", title)})
        if channel:
            rows.append({"label": "Copy channel", "command": lambda: self.copy_text("Channel", channel)})
        if it.settings is not None and it.info is not None and it.status in EDITABLE:
            rows += [None] + self._thumb_rows(it)
        if E.is_stream_link(it.url) and it.status not in ("downloading", "processing", "queued"):
            rows += [None, {"label": "Stream key and Referer…",
                            "command": lambda: self.after(10, lambda: self.app.edit_stream(it))}]
        if re.match(r"https?://", it.url or "", re.I):  # (a link only: an imported file may hold anything)
            rows += [None, {"label": "Open in browser", "command": lambda: webbrowser.open(it.url)}]
        PopupMenu(self.app.root, rows, e.x_root, e.y_root)

    def _thumb_rows(self, it):
        rows = [{"label": "Choose custom thumbnail…",
                 "command": lambda: self.after(10, lambda: self.app.choose_thumb(it))}]
        if it.settings.thumb:
            rows.append({"label": f"Use {E.site_name(E.site_of(it.url)) or 'the video'}'s thumbnail", "command": lambda: self.app.set_thumb(it, "")})
        return rows

    def copy_text(self, what, text):
        self.app.copy_text(text)
        self.app.log("info", f"{what} copied", text)

    def _draw_card(self, it, y, w, number):
        c, col, p = self.canvas, self.c, self.px
        x0, x1 = 1, w - 1
        _round_rect(c, x0, y, x1, y + p(CARD_H), p(12), fill=col["card"], outline=col["border"], tags="draw")
        # thumbnail
        tx, ty, tw, th = p(10), y + p(10), p(THUMB[0]), p(THUMB[1])
        photo = self._thumb(it, tw, th)
        if photo is not None:
            c.create_image(tx, ty, image=photo, anchor="nw", tags="draw")
        else:
            _round_rect(c, tx, ty, tx + tw, ty + th, p(8), fill=col["field"], outline="", tags="draw")
        if it.settings is not None and it.status != "unavailable":
            c.create_image(tx + p(5), ty + th - p(5), image=self._mode_badge(it.settings.mode), anchor="sw",
                           tags="draw")
        site = self._site_photo(E.site_of(it.url))
        if site is not None:  # where it comes from
            c.create_image(tx + p(5), ty + p(5), image=site, anchor="nw", tags="draw")
        if it.settings is not None and it.info is not None and it.status in EDITABLE:
            self._hit((tx, ty, tx + tw, ty + th), it, "thumb")
            if self._is_hover(it, "thumb"):
                c.create_image(tx + tw - p(5), ty + th - p(5), image=self._badge(("picture",)), anchor="se",
                               tags="draw")
        # position in the queue, under the thumbnail
        c.create_text(tx + tw / 2, y + p(98), text=f"{number} / {len(self.app.items)}", font=self.f_index,
                      fill=col["muted"], tags="draw")
        left, right = tx + tw + p(14), x1 - p(10)

        # row 1: title, actions, pill, remove
        busy = it.status in ("downloading", "processing")
        rx = self._trash_button(right, y + p(6), p(28), it, enabled=not busy) - p(6)
        rx = self._link_button(rx, y + p(6), p(28), it) - p(8)
        label, fg, bg = T.STATUS[it.status]
        text = it.pill_text if (it.status == "downloading" and it.pill_text) else label
        pw = self.f_pill.measure(text) + p(20)
        _round_rect(c, rx - pw, y + p(8), rx, y + p(32), p(12), fill=T.pick(bg), outline="", tags="draw")
        c.create_text(rx - pw / 2, y + p(20), text=text, font=self.f_pill, fill=T.pick(fg), tags="draw")
        rx -= pw + p(8)
        if it.status == "done":
            rx = self._button(rx, y + p(7), p(124), p(26), "Show in folder", it, "folder", icon="folder") - p(6)
            rx = self._button(rx, y + p(7), p(72), p(26), "Open", it, "open", icon="play") - p(8)
        elif it.status in ("failed", "cancelled", "blocked"):
            rx = self._button(rx, y + p(7), p(70), p(26), "Retry", it, "retry") - p(8)
        elif it.status == "ready" and it.info is not None:  # just this one, now (or next, during a run)
            rx = self._button(rx, y + p(7), p(110), p(26), "Download", it, "download", icon="download") - p(8)
        title = it.info.title if it.info else (it.title or it.url)
        c.create_text(left, y + p(20), text=self.fit(title, self.f_title, rx - left), anchor="w",
                      font=self.f_title, fill=col["text"], tags="draw")

        # row 2: info line
        meta = it.base_meta()
        if it.detail and it.status != "unavailable":
            meta = f"{meta}   ·   {it.detail}" if meta else it.detail
        color = (col["error"] if it.status in ("unavailable", "failed") else
                 col["warn"] if it.status == "blocked" else col["muted"])
        if it.status == "unavailable":
            c.create_text(left, y + p(34), text=meta, anchor="nw", width=right - left, font=self.f_text,
                          fill=color, tags="draw")
            return
        editable = it.info is not None and it.status in EDITABLE
        hint_kind = hint = None
        if it.name_problems and editable:
            hint_kind = "warn"
            hint = "⚠  " + it.name_problems[0] + (f"  (+{len(it.name_problems) - 1} more)"
                                                  if len(it.name_problems) > 1 else "")
        elif it.reviewing and editable:
            hint_kind, hint = "success", f"✓  Will be saved as {it.final_name}"
        room = right - left
        shown = self.fit(meta, self.f_text, room * 0.4 if hint else room)
        c.create_text(left, y + p(41), text=shown, anchor="w", font=self.f_text, fill=color, tags="draw")
        if hint:
            hx = left + (self.f_text.measure(shown) + p(16) if shown else 0)
            c.create_text(hx, y + p(41), text=self.fit(hint, self.f_small, right - hx), anchor="w", font=self.f_small,
                          fill=col[hint_kind], tags="draw")

        # row 3: name field, extension, cut button, chapters and subtitles buttons (just their icons when the name
        # field would get too narrow)
        fy, fh = y + p(53), p(27)
        cut_w = p(96)
        cut_label = E.fmt_time(it.cut.length) if it.cut else "Cut"
        # (state, action, icon, narrowest width): chapters next to Cut, subtitles left of it; coloured when on
        toggles = [(state, action, ic, least) for state, action, ic, least in (
            (chapters_toggle(it), "chapters", "list", 122), (subtitles_toggle(it, editable), "subs", "subtitles", 96))
            if state is not None and E.site_extras(E.site_of(it.url))]  # (posts have neither)
        widths = [max(p(least), self.f_text.measure(state[0]) + p(15 + 6 + 24)) for state, _, _, least in toggles]
        compact = right - left - cut_w - sum(widths) - p(6) * len(toggles) - p(70) < p(NAME_MIN)
        cx = self._button(right, fy, cut_w, fh, cut_label, it, "cut", "accent" if it.cut else "secondary",
                          enabled=editable, icon="scissors")
        for ((label, on, enabled), action, ic, _), bw in zip(toggles, widths):
            cx = self._button(cx - p(6), fy, p(34) if compact else bw, fh, "" if compact else label, it, action,
                              "accent" if on else "secondary", enabled=enabled, icon=ic)
        ext = "." + E.final_ext(it.settings) if (it.settings and it.info) else ""
        ex = cx - p(8) - p(54)
        c.create_text(ex, fy + fh / 2, text=ext, anchor="w", font=self.f_text, fill=col["muted"], tags="draw")
        nx1 = ex - p(8)
        border = col[hint_kind] if hint_kind else (col["strong"] if self._is_hover(it, "name") and editable
                                                    else col["field"])
        _round_rect(c, left, fy, nx1, fy + fh, p(8), fill=col["field"], outline=border, width=p(1), tags="draw")
        if self.editing is not it:
            c.create_text(left + p(10), fy + fh / 2, text=self.fit(it.filename, self.f_text, nx1 - left - p(20)),
                          anchor="w", font=self.f_text, fill=col["text"] if editable else col["faint"], tags="draw")
        if editable:
            self._hit((left, fy, nx1, fy + fh), it, "name")
        it._name_box = (left, fy, nx1, fy + fh)

        # row 4: dropdowns, narrower when they wouldn't fit the card
        dx, dy, dh = left, y + p(85), p(27)
        controls = controls_for(it)
        want = sum(p(spec[1] * 1.1) for spec in controls)
        avail = right - left - p(6) * max(0, len(controls) - 1)
        squeeze = min(1.0, avail / want) if want else 1.0
        for key, width, values, current, enabled, prefix in controls:
            dw = int(p(width * 1.1) * squeeze)
            hot = enabled and self._is_hover(it, "dd", key)
            _round_rect(c, dx, dy, dx + dw, dy + dh, p(8), fill=col["field_hover"] if hot else col["field"],
                        outline="", tags="draw")
            pairs = [v if isinstance(v, tuple) else (v, v) for v in values]
            label = prefix + next((lbl for v, lbl in pairs if v == current), str(current))
            c.create_text(dx + p(10), dy + dh / 2, text=self.fit(label, self.f_text, dw - p(32)), anchor="w",
                          font=self.f_text, fill=col["text"] if enabled else col["faint"], tags="draw")
            mx, my = dx + dw - p(14), dy + dh / 2
            c.create_line(mx - p(4), my - p(2), mx, my + p(2), mx + p(4), my - p(2),
                          fill=col["muted"] if enabled else col["faint"], width=p(1.5), tags="draw")
            if enabled:
                self._hit((dx, dy, dx + dw, dy + dh), it, "dd", key)
            dx += dw + p(6)

        # progress bar
        if it.status in ("downloading", "processing", "done", "failed", "cancelled"):
            bcol = {"done": col["success"], "failed": col["error"], "cancelled": col["warn"]}.get(it.status,
                                                                                                 col["accent"])
            by, bx0, bx1 = y + p(CARD_H - 6), p(10), x1 - p(10)
            c.create_rectangle(bx0, by, bx1, by + p(4), fill=col["field"], outline="", tags="draw")
            if it.frac > 0:
                c.create_rectangle(bx0, by, bx0 + (bx1 - bx0) * min(1.0, it.frac), by + p(4), fill=bcol,
                                   outline="", tags="draw")

    def forget_thumb(self, url):
        self.photos.pop(url, None)
        self.app.thumbs.forget(url)

    def _thumb(self, it, tw, th):
        url = it.thumb_url
        if not url:
            return None
        self.visible_urls.add(url)
        photo = self.photos.get(url)
        if photo is not None:
            self.photos.move_to_end(url)
            return photo

        def got(pil, url=url):
            try:
                self.photos[url] = ImageTk.PhotoImage(pil, master=self.canvas)
            except tk.TclError:
                return
            while len(self.photos) > 150:
                self.photos.popitem(last=False)
            if url in self.visible_urls:
                self.schedule()
        # (local: only the picture the user chose is opened from disk; a site's thumbnail must be a web address)
        self.app.thumbs.request(url, (tw, th), got, radius=self.px(8), wanted=lambda u=url: u in self.visible_urls,
                                local=bool(it.settings is not None and it.settings.thumb and url == it.settings.thumb))
        return None

    # ---- input -----------------------------------------------------------------------------
    def _hit_at(self, x, y):
        for x0, y0, x1, y1, it, action, data in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return it, action, data
        return None

    def _set_hover(self, key):
        if key != self.hover:
            self.hover = key
            self.canvas.configure(cursor="xterm" if key and key[1] == "name" else "hand2" if key else "")
            self.schedule()

    def _motion(self, e):
        h = self._hit_at(e.x, e.y)
        self._set_hover((h[0].uid, h[1], h[2]) if h else None)

    def _click(self, e):
        h = self._hit_at(e.x, e.y)
        if self.editing is not None and (h is None or h[1] != "name"):
            self.stop_editing()
        if h is None:
            return
        it, action, data = h
        app = self.app
        if action == "remove":
            app.remove_item(it)
        elif action == "link":
            self.copy_link(it)
        elif action == "retry":
            app.retry_item(it)
        elif action == "download":
            self.after(10, lambda: app.download_now(it))  # after this click (a name question may open)
        elif action == "open":
            if it.path and os.path.exists(it.path):
                try:
                    os.startfile(it.path)
                except OSError as ex:  # (no app for this kind of file)
                    app.log("warn", f"Couldn't open {os.path.basename(it.path)}",
                            f"{ex.strerror or ex}. Show in folder opens its folder.")
            elif it.path:
                app.log("warn", f"{os.path.basename(it.path)} isn't there any more", "it was moved or deleted")
        elif action == "folder":
            if it.path and os.path.exists(it.path):
                subprocess.Popen(["explorer", "/select,", os.path.normpath(it.path)])
        elif action == "cut":
            app.open_cutter(it)
        elif action == "chapters":
            p = PopupMenu.current
            if p is not None and getattr(p, "_card_dd", None) == (it.uid, "chapters"):
                return  # clicking it again closes it
            self.after_idle(lambda: self._open_chapters_menu(it))
        elif action == "subs":
            self.after(10, lambda: app.open_subtitles(it))  # after this click: the window takes the mouse
        elif action == "thumb":
            # after this click: the menu would be closed by it, and the file window would keep the mouse
            if it.settings.thumb:
                self.after_idle(lambda: PopupMenu(app.root, self._thumb_rows(it), e.x_root, e.y_root))
            else:
                self.after(10, lambda: app.choose_thumb(it))
        elif action == "name":
            PopupMenu.close_current()
            self.start_editing(it, e.x)
            return "break"  # else customtkinter gives the focus to whatever was clicked: the canvas, not the box
        elif action == "dd":
            p = PopupMenu.current
            if p is not None and getattr(p, "_card_dd", None) == (it.uid, data):
                return  # clicking the open dropdown again closes it (the global click handler does that)
            # open after this click has finished: PopupMenu's global click handler sees the same click next
            # and would close a popup created right now
            self.after_idle(lambda: self._open_dropdown(it, data, e))

    def _open_dropdown(self, it, key, e):
        spec = next((s for s in controls_for(it) if s[0] == key), None)
        if spec is None:
            return
        _key, width, values, current, _enabled, _prefix = spec
        box = next((h for h in self.hits if h[4] is it and h[5] == "dd" and h[6] == key), None)
        if box is None:  # scrolled away meanwhile
            return
        pairs = [v if isinstance(v, tuple) else (v, v) for v in values]
        entries = [{"label": lbl, "checked": v == current, "command": lambda v=v: self._choose(it, key, v)}
                   for v, lbl in pairs]
        rx, ry = self.canvas.winfo_rootx(), self.canvas.winfo_rooty()
        menu = PopupMenu(self.app.root, entries, int(rx + box[0]), int(ry + box[3] + self.px(4)),
                         min_width=int(box[2] - box[0]), flip_y=int(ry + box[1] - self.px(4)),
                         initial=next((i for i, (v, _) in enumerate(pairs) if v == current), -1))
        menu._card_dd = (it.uid, key)

    def _open_chapters_menu(self, it):
        box = next((h for h in self.hits if h[4] is it and h[5] == "chapters"), None)
        if box is None:
            return
        rx, ry = self.canvas.winfo_rootx(), self.canvas.winfo_rooty()
        menu = PopupMenu(self.app.root, chapters_menu(it.settings, self.schedule,
                                                      lambda: self.app.can_edit(it, "Chapters")), int(rx + box[0]),
                         int(ry + box[3] + self.px(4)), min_width=int(box[2] - box[0]),
                         flip_y=int(ry + box[1] - self.px(4)))
        menu._card_dd = (it.uid, "chapters")

    def _choose(self, it, key, v):
        if not self.app.can_edit(it, "Choice"):
            return
        s = it.settings
        if key == "mode":
            s.mode = v
        elif key == "quality":
            s.quality = v
        elif key == "vformat":
            s.video_format = v
        elif key == "aquality":
            s.audio_quality = v
        elif key == "aformat":
            s.audio_format = v
        elif key == "cover" and v == "Custom":
            self.after(10, lambda: self.app.choose_thumb(it))  # once the menu is gone
        elif key == "cover":
            s.cover, s.thumb = v, ""
        elif key == "lang":
            tracks = it.info.audio_tracks
            s.audio_lang = None if v == tracks[0][0] else v
        elif key == "chformat":
            s.chapters_format = v
        if key in ("mode", "vformat", "aformat", "chformat"):
            self.app.schedule_names()  # the extension changed
        self.schedule()

    # ---- editing the name ---------------------------------------------------------------------
    def start_editing(self, it, x=None):
        """x: where it was clicked, on the canvas."""
        if self.editing is it:
            if x is not None:  # on the edge, next to the text box itself
                place_cursor(self.entry, x - self.entry.winfo_x())
            return
        self.editing = it  # straight from one name to the next: the box just moves there
        col = self.colors()
        self.entry.configure(bg=col["field"], fg=col["text"], insertbackground=col["text"],
                             selectbackground=col["accent"], selectforeground="#ffffff")
        self._setting = True
        self.entry_var.set(it.filename)
        self._setting = False
        self._new_step = True
        self.redraw()
        self.entry.focus_set()
        self.entry.icursor("end")
        self.entry.select_range(0, "end")
        self.entry.xview_moveto(0)
        first = self.f_text.measure(it.filename[:1])
        if x is not None and x < it._name_box[0] + self.px(10) + first / 2:  # before the text: start there
            place_cursor(self.entry, 0)

    def _entry_written(self, *_):
        if getattr(self, "_setting", False) or self.editing is None:
            return
        # (a Backspace next to an emoji leaves half of it in Tk's box: not kept, it can't be saved)
        it, new = self.editing, E.clean_text(self.entry_var.get())
        if new == it.filename:
            return
        now = time.monotonic()
        # typing in one go is one undo step, like a normal text box; a pause starts a new one
        if not it.name_undo or now - self._last_edit > 0.8 or getattr(self, "_new_step", False):
            it.name_undo.append(it.filename)
            del it.name_undo[:-100]
        self._new_step = False
        self._last_edit = now
        it.name_redo.clear()
        it.filename = new
        self.app.schedule_names()

    def _set_entry(self, it, name):
        it.filename = name
        self._setting = True
        self.entry_var.set(name)
        self._setting = False
        self.entry.icursor("end")
        self.entry.selection_clear()
        self._new_step = True
        self.app.schedule_names()

    def _undo(self, e=None):
        it = self.editing
        if it is not None and it.name_undo:
            it.name_redo.append(it.filename)
            self._set_entry(it, it.name_undo.pop())
        return "break"

    def _redo(self):
        it = self.editing
        if it is not None and it.name_redo:
            it.name_undo.append(it.filename)
            self._set_entry(it, it.name_redo.pop())

    def stop_editing(self):
        if self.editing is None:
            return
        self.editing = None
        self._hide_editor()
        self.schedule()

    def _hide_editor(self):
        if self._entry_focused():
            self.canvas.focus_set()  # don't leave the keyboard in a box that can't be seen
        self.canvas.itemconfigure(self.editor, state="hidden")

    def _entry_focused(self):
        try:
            return self.entry.focus_get() is self.entry
        except (KeyError, tk.TclError):  # the focus is in a widget tkinter doesn't know
            return False

    def _focus_left(self):
        """The box lost the focus; unless it got it back right away, editing is over."""
        if not self._entry_focused():
            self.stop_editing()

    def _place_editor(self, on_screen):
        it = self.editing
        if it is None:
            return
        if id(it) not in on_screen or it.status not in EDITABLE:
            self.editing = None
            self._hide_editor()
            return
        x0, y0, x1, y1 = it._name_box
        self.canvas.coords(self.editor, x0 + self.px(9), (y0 + y1) / 2)
        self.canvas.itemconfigure(self.editor, width=x1 - x0 - self.px(18), height=y1 - y0 - self.px(8),
                                  state="normal")

    def set_name(self, it, name):
        """The app changed a name (auto-fix): update the editor too if it's open on this item."""
        if name != it.filename:
            it.name_undo.append(it.filename)  # an auto-fix can be undone too
            it.name_redo.clear()
        if self.editing is it:
            self._setting = True
            self.entry_var.set(name)
            self._setting = False
            self._new_step = True
        self.refresh(it)


__all__ = ["Item", "VirtualQueue", "THUMB", "CARD_H", "ellipsize"]
