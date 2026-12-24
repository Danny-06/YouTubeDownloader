"""Window for picking which videos of a playlist to add. Unavailable entries are shown but can't be picked.

The list is drawn on a plain tk Canvas and only the rows in view exist at any time, so a playlist of
thousands of videos opens instantly and scrolls smoothly (one widget per row would take seconds).
"""

import tkinter as tk
import tkinter.font as tkfont
import webbrowser

import customtkinter as ctk
from PIL import ImageTk

from . import engine as E
from . import theme as T
from .widgets import PopupMenu, after_for, button, center_on, click_anywhere, prepare_dialog, show_dialog

ROW_H = 70  # logical px (scaled for the display)
THUMB = (96, 54)


def _round_rect(c, x0, y0, x1, y1, r, **kw):
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
           x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return c.create_polygon(pts, smooth=True, **kw)


class PlaylistList(tk.Frame):
    def __init__(self, master, dialog, entries):
        self.bg = T.pick(T.SURFACE)
        super().__init__(master, bg=self.bg, highlightthickness=0, bd=0)
        self.dialog = dialog
        self.s = ctk.ScalingTracker.get_widget_scaling(dialog)
        self.all = entries
        self.view = list(entries)
        self.hover = None
        self.wheel_rest = 0.0  # a wheel step smaller than a row, carried to the next one
        self.photos = {}  # entry index -> PhotoImage
        self.bind("<Destroy>", lambda e: self.photos.clear() if e.widget is self else None, add="+")
        self.visible = set()
        self._redraw_pending = False
        self.font_title = tkfont.Font(family=T.FAMILY, size=-self.px(15))
        self.font_meta = tkfont.Font(family=T.FAMILY, size=-self.px(12))
        self.font_pill = tkfont.Font(family=T.FAMILY, size=-self.px(12), weight="bold")
        self.font_check = tkfont.Font(family=T.FAMILY, size=-self.px(14), weight="bold")
        self.font_link = tkfont.Font(family=T.FAMILY, size=-self.px(13))
        self.font_link_u = tkfont.Font(family=T.FAMILY, size=-self.px(13), underline=True)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, bg=self.bg, highlightthickness=0, bd=0, yscrollincrement=self.px(22))
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.bar = ctk.CTkScrollbar(self, command=self.canvas.yview, button_color=T.FIELD_HOVER,
                                    button_hover_color=T.BORDER_STRONG, fg_color="transparent")
        self.bar.grid(row=0, column=1, sticky="ns", padx=(2, 4), pady=4)
        self.canvas.configure(yscrollcommand=self._on_scroll)
        self.canvas.bind("<Configure>", lambda e: self.relayout())
        self.canvas.bind("<Motion>", self._motion)
        self.canvas.bind("<Leave>", lambda e: self._set_hover(None))
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Button-3>", self._context)
        self.link_hot = None  # row whose "Copy link" is under the mouse
        self.link_boxes = {}  # view row -> (x0, x1) of its "Copy link" text, in canvas coordinates

    def px(self, v):
        return int(round(v * self.s))

    # ---- layout / drawing ------------------------------------------------------------
    def set_view(self, entries):
        self.view = entries
        self.hover = None
        self.canvas.yview_moveto(0)
        self.relayout()

    def relayout(self):
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        total = len(self.view) * self.px(ROW_H)
        self.canvas.configure(scrollregion=(0, 0, w, max(total, h)))
        self.redraw()

    def _on_scroll(self, first, last):
        self.bar.set(first, last)
        self.schedule_redraw()

    def schedule_redraw(self):
        if not self._redraw_pending:
            self._redraw_pending = True
            self.after_idle(self.redraw)

    def _follow_scaling(self):
        """The dialog was moved to a screen with other scaling: sizes and fonts follow it."""
        try:
            s = ctk.ScalingTracker.get_widget_scaling(self.dialog)
        except (KeyError, tk.TclError):
            return
        if s == self.s:
            return
        self.s = s
        for font, size in ((self.font_title, 15), (self.font_meta, 12), (self.font_pill, 12), (self.font_check, 14),
                           (self.font_link, 13), (self.font_link_u, 13)):
            font.configure(size=-self.px(size))
        self.canvas.configure(yscrollincrement=self.px(22))
        total = len(self.view) * self.px(ROW_H)
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(), max(total, self.canvas.winfo_height())))
        self.photos.clear()  # drawn for the old size

    def redraw(self):
        self._redraw_pending = False
        self._follow_scaling()
        c = self.canvas
        c.delete("row")
        self.link_boxes = {}
        top, h, R = c.canvasy(0), c.winfo_height(), self.px(ROW_H)
        first = max(0, int(top // R))
        last = min(len(self.view), int((top + h) // R) + 1)
        self.visible = {self.view[i].index for i in range(first, last)}
        for i in range(first, last):
            self._draw_row(i, self.view[i], i * R)
        if not self.view:
            c.create_text(c.winfo_width() / 2, top + self.px(50), text=self.dialog.empty_text(),
                          fill=T.pick(T.MUTED), font=self.font_title, tags="row")

    def _draw_row(self, i, e, y):
        c, px = self.canvas, self.px
        w, R = c.winfo_width(), px(ROW_H)
        bad = bool(e.unavailable)
        checked = not bad and e.index in self.dialog.chosen
        mid = y + R / 2
        if i == self.hover and not bad:
            _round_rect(c, px(4), y + px(2), w - px(4), y + R - px(2), px(10), fill=T.pick(T.FIELD), tags="row")
        # checkbox
        x0, size = px(14), px(22)
        if checked:
            _round_rect(c, x0, mid - size / 2, x0 + size, mid + size / 2, px(5), fill=T.pick(T.ACCENT), tags="row")
            c.create_text(x0 + size / 2, mid, text="✓", fill="#ffffff", font=self.font_check, tags="row")
        else:
            _round_rect(c, x0, mid - size / 2, x0 + size, mid + size / 2, px(5), fill=T.pick(T.FIELD) if bad else "",
                        outline=T.pick(T.FAINT if bad else T.BORDER_STRONG), width=px(2), tags="row")
        c.create_text(px(60), mid, text=str(e.index), fill=T.pick(T.FAINT), font=self.font_meta, tags="row")
        # thumbnail
        tx, tw, th = px(84), px(THUMB[0]), px(THUMB[1])
        photo = self.photos.get(e.index)
        if photo is not None:
            c.create_image(tx, mid - th / 2, image=photo, anchor="nw", tags="row")
        else:
            _round_rect(c, tx, mid - th / 2, tx + tw, mid + th / 2, px(6), fill=T.pick(T.FIELD), tags="row")
            episode = e.poster_episode
            if not bad and (episode or e.thumb_url):
                self.dialog.app.thumbs.request(episode or e.thumb_url, (tw, th),
                                               lambda im, k=e.index: self._thumb(k, im), radius=px(6),
                                               wanted=lambda k=e.index: k in self.visible, episode=episode)
        # text
        x = tx + tw + px(14)
        right = w - px(16)
        if bad:
            label = e.unavailable
            pw = self.font_pill.measure(label) + px(20)
            fg, bgc = (T.WARN, T.WARN_BG) if label in ("Private", "Members only") else (T.ERROR, T.ERROR_BG)
            _round_rect(c, right - pw, mid - px(12), right, mid + px(12), px(12), fill=T.pick(bgc), tags="row")
            c.create_text(right - pw / 2, mid, text=label, fill=T.pick(fg), font=self.font_pill, tags="row")
            right -= pw + px(12)
            if e.url:
                hot = self.link_hot == i
                lw = self.font_link.measure("Copy link")
                c.create_text(right, mid, text="Copy link", anchor="e", font=self.font_link_u if hot else self.font_link,
                              fill=T.pick(T.ACCENT_TEXT if hot else T.MUTED), tags="row")
                self.link_boxes[i] = (right - lw - px(4), right + px(4))
                right -= lw + px(16)
        title = e.title.strip("[]") if bad and e.title.startswith("[") else e.title
        c.create_text(x, mid - px(10), text=self._fit(title, self.font_title, right - x), anchor="w",
                      fill=T.pick(T.FAINT if bad else T.TEXT), font=self.font_title, tags="row")
        meta = " · ".join(v for v in (E.fmt_duration(e.duration), e.channel) if v) or (
            "Can't be downloaded" if bad else "")
        c.create_text(x, mid + px(12), text=self._fit(meta, self.font_meta, right - x), anchor="w",
                      fill=T.pick(T.MUTED), font=self.font_meta, tags="row")

    @staticmethod
    def _fit(text, font, width):
        if width <= 0:
            return ""
        if font.measure(text) <= width:
            return text
        lo, hi = 0, len(text)
        while lo < hi:  # longest prefix that fits with an ellipsis
            mid = (lo + hi + 1) // 2
            if font.measure(text[:mid] + "…") <= width:
                lo = mid
            else:
                hi = mid - 1
        return text[:lo].rstrip() + "…"

    def _thumb(self, index, im):
        try:
            self.photos[index] = ImageTk.PhotoImage(im, master=self.canvas)
        except tk.TclError:
            return  # dialog closed
        if index in self.visible:
            self.schedule_redraw()

    # ---- input ---------------------------------------------------------------------------
    def _row_at(self, y):
        i = int(self.canvas.canvasy(y) // self.px(ROW_H))
        return i if 0 <= i < len(self.view) else None

    def _set_hover(self, i):
        if i != self.hover:
            self.hover = i
            self.schedule_redraw()

    def _on_link(self, i, x):
        box = self.link_boxes.get(i)
        return box is not None and box[0] <= self.canvas.canvasx(x) <= box[1]

    def _motion(self, event):
        i = self._row_at(event.y)
        self._set_hover(i)
        hot = i if i is not None and self._on_link(i, event.x) else None
        if hot != self.link_hot:
            self.link_hot = hot
            self.canvas.configure(cursor="hand2" if hot is not None else "")
            self.schedule_redraw()

    def _click(self, event):
        i = self._row_at(event.y)
        if i is None:
            return
        if self._on_link(i, event.x):
            self.dialog.copy_links([self.view[i]])
        else:
            self.dialog.toggle(self.view[i])

    def _context(self, event):
        i = self._row_at(event.y)
        if i is None or not self.view[i].url:
            return
        e = self.view[i]
        rows = [{"label": "Copy link", "command": lambda: self.dialog.copy_links([e])}]
        if e.title and not e.unavailable:  # the title of an unavailable one is only "[Private video]"
            rows.append({"label": "Copy title", "command": lambda: self.dialog.app.copy_text(e.title)})
        if e.channel:
            rows.append({"label": "Copy channel", "command": lambda: self.dialog.app.copy_text(e.channel)})
        rows += [None, {"label": "Open in browser", "command": lambda: webbrowser.open(e.url)}]
        PopupMenu(self.dialog, rows, event.x_root, event.y_root)

    def wheel(self, event):
        self.wheel_rest += -event.delta / 120 * 3
        steps = int(self.wheel_rest)  # towards zero; the rest waits for the next small step
        self.wheel_rest -= steps
        if steps:
            self.canvas.yview_scroll(steps, "units")


class PlaylistDialog(ctk.CTkToplevel):
    def __init__(self, app, playlist, on_add):
        super().__init__(app.root, fg_color=T.BG)
        prepare_dialog(self, app.root, "Choose videos")
        self.app, self.playlist, self.on_add = app, playlist, on_add
        self.minsize(620, 480)
        center_on(self, app.root, 780, 680)
        self.chosen = {e.index for e in playlist.entries if not e.unavailable}
        self.available = playlist.available
        self.query = ""

        wrap = ctk.CTkFrame(self, fg_color="transparent")
        wrap.pack(fill="both", expand=True, padx=20, pady=18)
        wrap.columnconfigure(0, weight=1)
        wrap.rowconfigure(2, weight=1)

        title = playlist.title if len(playlist.title) <= 70 else playlist.title[:69] + "…"
        ctk.CTkLabel(wrap, text=title, font=T.font(20, "bold"), text_color=T.TEXT, anchor="w").grid(
            row=0, column=0, sticky="ew")
        self.unavailable = [e for e in playlist.entries if e.unavailable]
        bad = len(self.unavailable)
        meta_row = ctk.CTkFrame(wrap, fg_color="transparent")
        meta_row.grid(row=1, column=0, sticky="new", pady=(2, 12))
        cut = len(playlist.entries) == E.PLAYLIST_MAX and not all(e.youtube for e in playlist.entries)
        meta = [playlist.channel, f"Showing the first {E.PLAYLIST_MAX} videos" if cut else f"{len(playlist.entries)} videos"]
        ctk.CTkLabel(meta_row, text=" · ".join(m for m in meta if m), font=T.font(13), text_color=T.MUTED,
                     anchor="w").pack(side="left")
        if bad:
            kinds = {}
            for e in self.unavailable:
                kinds[e.unavailable] = kinds.get(e.unavailable, 0) + 1
            detail = ", ".join(f"{n} {k.lower()}" for k, n in sorted(kinds.items(), key=lambda kv: -kv[1]))
            ctk.CTkLabel(meta_row, text=f"  ·  {bad} can't be downloaded ({detail})", font=T.font(13, "bold"),
                         text_color=T.WARN, anchor="w").pack(side="left")

        box = ctk.CTkFrame(wrap, fg_color=T.SURFACE, corner_radius=14, border_width=1, border_color=T.BORDER)
        box.grid(row=2, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(3, weight=1)
        tools = ctk.CTkFrame(box, fg_color="transparent")
        tools.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 6))
        tools.columnconfigure(0, weight=1)
        self.filter_entry = ctk.CTkEntry(tools, placeholder_text="Filter by title…", height=34, corner_radius=8,
                                         border_width=0, fg_color=T.FIELD, text_color=T.TEXT, font=T.font(13))
        self.filter_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        click_anywhere(self.filter_entry)
        self.filter_entry.bind("<KeyRelease>", lambda e: self._filter_soon())
        self._filter_job = None
        button(tools, "Select all", lambda: self.select(True), kind="secondary", height=34, width=108).grid(
            row=0, column=1, padx=(0, 6))
        button(tools, "Select none", lambda: self.select(False), kind="secondary", height=34, width=108).grid(
            row=0, column=2)
        self.show = "all"
        if bad:
            shows = tools_row2 = ctk.CTkFrame(box, fg_color="transparent")
            shows.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 6))
            self.show_labels = {f"All  {len(playlist.entries)}": "all",
                                f"Available  {len(self.available)}": "available",
                                f"Can't download  {bad}": "unavailable"}
            self.show_seg = ctk.CTkSegmentedButton(
                tools_row2, values=list(self.show_labels), command=self._show_changed, font=T.font(13), height=32,
                corner_radius=8, fg_color=T.FIELD, unselected_color=T.FIELD, unselected_hover_color=T.FIELD_HOVER,
                selected_color=T.ACCENT, selected_hover_color=T.ACCENT_HOVER, text_color=T.TEXT)
            self.show_seg.set(next(iter(self.show_labels)))
            self.show_seg.pack(side="left")
            self.copy_bad_btn = button(tools_row2, f"Copy {bad} unavailable link{'s' if bad != 1 else ''}",
                                       lambda: self.copy_links(self.unavailable), kind="ghost", height=32, font=T.font(13))
            self.copy_bad_btn.pack(side="right")

        self.list = PlaylistList(box, self, playlist.entries)
        self.list.grid(row=3, column=0, sticky="nsew", padx=(8, 4), pady=(0, 10))
        self.bind("<MouseWheel>", self.list.wheel)

        foot = ctk.CTkFrame(wrap, fg_color="transparent")
        foot.grid(row=3, column=0, sticky="ew", pady=(14, 0))
        foot.columnconfigure(0, weight=1)
        self.count = ctk.CTkLabel(foot, text="", font=T.font(13), text_color=T.MUTED, anchor="w")
        self.count.grid(row=0, column=0, sticky="w")
        button(foot, "Cancel", self.destroy, kind="ghost", width=90).grid(row=0, column=1, padx=(0, 8))
        self.add_btn = button(foot, "Add", self.add, kind="primary", width=150)
        self.add_btn.grid(row=0, column=2)

        self.bind("<Escape>", lambda e: self.destroy())
        self.update_count()
        show_dialog(self)

    # ---- filter / selection -------------------------------------------------------------
    def _filter_soon(self):
        if self._filter_job:
            self.after_cancel(self._filter_job)
        self._filter_job = self.after(120, self.apply_filter)

    def apply_filter(self, query=None, force=False):
        self._filter_job = None
        q = (self.filter_entry.get() if query is None else query).strip().lower()
        if q == self.query and not force:
            return
        self.query = q

        def shown(e):
            if self.show == "available" and e.unavailable or self.show == "unavailable" and not e.unavailable:
                return False
            return not q or q in e.title.lower() or q in e.unavailable.lower()
        self.list.set_view([e for e in self.playlist.entries if shown(e)])

    def _show_changed(self, label):
        self.show = self.show_labels[label]
        self.apply_filter(force=True)

    def empty_text(self):
        if self.query:
            return f"No titles contain “{self.query}”"
        return "Every video in this playlist can be downloaded" if self.show == "unavailable" else "Nothing to show"

    def copy_links(self, entries):
        urls = [e.url for e in entries if e.url]
        if not urls:
            return
        self.clipboard_clear()
        self.clipboard_append("\n".join(urls))
        self.flash(f"Copied {len(urls)} links" if len(urls) > 1 else "Link copied")

    def flash(self, text):
        self.count.configure(text=f"✓  {text}", text_color=T.SUCCESS)
        if getattr(self, "_flash_job", None):
            self.after_cancel(self._flash_job)
        self._flash_job = after_for(self, 1800, self.update_count)

    def toggle(self, entry):
        if entry.unavailable:
            return
        self.chosen.symmetric_difference_update({entry.index})
        self.list.schedule_redraw()
        self.update_count()

    def select(self, value):
        # Applies to what the current filter shows.
        idx = {e.index for e in self.list.view if not e.unavailable}
        if value:
            self.chosen |= idx
        else:
            self.chosen -= idx
        self.list.schedule_redraw()
        self.update_count()

    def selected(self):
        return [e for e in self.playlist.entries if not e.unavailable and e.index in self.chosen]

    def update_count(self):
        n, total = len(self.chosen), len(self.available)
        self._flash_job = None
        self.count.configure(text=f"{n} of {total} available videos selected", text_color=T.MUTED)
        self.add_btn.configure(text=f"Add {n} video{'s' if n != 1 else ''}" if n else "Add",
                               state="normal" if n else "disabled")

    def add(self):
        chosen = self.selected()
        self.grab_release()
        self.destroy()
        self.on_add(chosen)
