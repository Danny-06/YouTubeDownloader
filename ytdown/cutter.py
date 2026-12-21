"""Cut editor: choose where a video starts and ends, with a frame preview, playback with sound, and a
zoomable timeline (filmstrip + waveform) that stays precise on videos that are hours long.
"""

import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from collections import OrderedDict

import customtkinter as ctk
from PIL import ImageTk

from . import engine as E
from . import media as M
from . import theme as T
from .widgets import button, center_on, click_anywhere, icon, prepare_dialog, show_dialog

MIN_SPAN = 2.0  # seconds across the timeline at the deepest zoom
MIN_CUT = 0.5  # shortest result allowed
PREVIEW_SECONDS = 4.0  # "Play the end": how long before the end it starts
TICK_STEPS = [0.04, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200]


class Timeline(tk.Canvas):
    """Overview bar + ruler + filmstrip + waveform, with the two cut handles and the playhead."""

    OVER_H, RULER_H, STRIP_H, WAVE_H, SIDE = 22, 22, 56, 56, 14

    def __init__(self, master, ed):
        self.ed = ed
        self.s = ctk.ScalingTracker.get_widget_scaling(ed)
        super().__init__(master, highlightthickness=0, bd=0, height=self.px(self.OVER_H + self.RULER_H + self.STRIP_H
                                                                              + self.WAVE_H + 48))
        self.font = tkfont.Font(family=T.FAMILY, size=-self.px(13))
        self.font_b = tkfont.Font(family=T.FAMILY, size=-self.px(13), weight="bold")
        self.photos = {}
        self.drag = None
        self._moved = False
        self._pending = False
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Double-Button-1>", self._double)
        self.bind("<Motion>", self._hover)
        self.bind("<MouseWheel>", self._wheel)

    def px(self, v):
        return int(round(v * self.s))

    # ---- geometry ---------------------------------------------------------------------------
    def rows(self):
        p = self.px
        y0 = p(4)
        over = (y0, y0 + p(self.OVER_H))
        ruler = (over[1] + p(8), over[1] + p(8) + p(self.RULER_H))
        strip = (ruler[1], ruler[1] + p(self.STRIP_H))
        wave = (strip[1] + p(4), strip[1] + p(4) + p(self.WAVE_H))
        return over, ruler, strip, wave

    def span(self):
        return self.px(self.SIDE), max(self.px(self.SIDE) + 10, self.winfo_width() - self.px(self.SIDE))

    def x_of(self, t):
        l, r = self.span()
        v0, v1 = self.ed.view
        return l + (t - v0) / (v1 - v0) * (r - l)

    def t_of(self, x):
        l, r = self.span()
        v0, v1 = self.ed.view
        return v0 + (x - l) / (r - l) * (v1 - v0)

    def over_x(self, t):
        l, r = self.span()
        return l + t / max(1e-6, self.ed.dur) * (r - l)

    def over_t(self, x):
        l, r = self.span()
        return (x - l) / (r - l) * self.ed.dur

    # ---- drawing ------------------------------------------------------------------------------
    def schedule(self):
        if not self._pending:
            self._pending = True
            self.after_idle(self.redraw)

    def redraw(self):
        self._pending = False
        if not self.winfo_exists():  # (the window was closed meanwhile)
            return
        ed, p = self.ed, self.px
        c = {k: T.pick(v) for k, v in dict(bg=T.SURFACE, field=T.FIELD, border=T.BORDER_STRONG, text=T.TEXT,
                                           muted=T.MUTED, faint=T.FAINT, accent=T.ACCENT, abg=T.ACCENT_BG,
                                           wave=T.ACCENT_TEXT, warn=T.WARN).items()}
        self.configure(bg=c["bg"])
        self.delete("all")
        if ed.dur <= 0:
            return
        over, ruler, strip, wave = self.rows()
        l, r = self.span()
        v0, v1 = ed.view

        # overview: whole video, the kept part, and which part the timeline below shows
        self.create_rectangle(l, over[0] + p(5), r, over[1] - p(5), fill=c["field"], outline="")
        self.create_rectangle(self.over_x(ed.start), over[0] + p(5), self.over_x(ed.end), over[1] - p(5),
                              fill=c["abg"], outline="")
        vx0, vx1 = self.over_x(v0), max(self.over_x(v1), self.over_x(v0) + p(6))
        self.create_rectangle(vx0, over[0] + p(1), vx1, over[1] - p(1), outline=c["accent"], width=p(2))
        px_ = self.over_x(ed.playhead)
        self.create_line(px_, over[0] + p(2), px_, over[1] - p(2), fill=c["text"], width=p(1), tags="ph_over")

        # ruler
        step = self._tick_step((v1 - v0) / max(1, r - l) * p(95))
        t = (int(v0 / step)) * step
        while t <= v1 + step:
            x = self.x_of(t)
            if l - 1 <= x <= r + 1:
                self.create_line(x, ruler[1] - p(6), x, ruler[1], fill=c["faint"])
                self.create_text(x + p(3), ruler[0] + p(8), text=E.fmt_time(t, ms=step < 1), anchor="w",
                                 fill=c["muted"], font=self.font)
            t += step

        # filmstrip
        th = strip[1] - strip[0]
        tw = max(p(20), int(th * ed.src_aspect))
        n = int((r - l) / tw) + 2
        tile_dur = (v1 - v0) * tw / (r - l)
        k0 = int(v0 / tile_dur)
        self.create_rectangle(l, strip[0], r, strip[1], fill=c["field"], outline="")
        for k in range(k0, k0 + n):
            t = k * tile_dur
            x = self.x_of(t)
            if x > r or t > ed.dur:
                break
            img = ed.tile(t + tile_dur / 2, (tw, th))
            if img is not None:
                self.create_image(x, strip[0], image=img, anchor="nw")
        # waveform
        mid = (wave[0] + wave[1]) / 2
        half = (wave[1] - wave[0]) / 2 - p(2)
        self.create_rectangle(l, wave[0], r, wave[1], fill=c["field"], outline="")
        cols = ed.audio.column_peaks(v0, v1, int(r - l)) if ed.audio is not None else []
        top, bottom = [], []
        for i, v in enumerate(cols):
            if v is None:
                continue
            h = max(p(1), (v ** 0.6) * half)
            top += [l + i, mid - h]
            bottom += [l + i, mid + h]
        if len(top) >= 4:
            pts = top + [coord for pair in reversed(list(zip(bottom[0::2], bottom[1::2]))) for coord in pair]
            self.create_polygon(pts, fill=c["wave"], outline="")
        if ed.audio_note:
            self.create_text((l + r) / 2, mid, text=ed.audio_note, fill=c["muted"], font=self.font)
        # clip to the track area
        self.create_rectangle(0, ruler[0], l, wave[1] + 1, fill=c["bg"], outline="")
        self.create_rectangle(r, ruler[0], self.winfo_width(), wave[1] + 1, fill=c["bg"], outline="")

        # removed parts: shaded
        xs, xe = self.x_of(ed.start), self.x_of(ed.end)
        for a, b in ((l, min(xs, r)), (max(xe, l), r)):
            if b > a:
                self.create_rectangle(a, strip[0], b, wave[1], fill=c["bg"], outline="", stipple="gray75")
        # handles
        for which, x in (("start", xs), ("end", xe)):
            if l - p(12) <= x <= r + p(12):
                self._handle(x, which, strip, wave, c)
        # playhead
        self._playhead(c, ruler, wave)

    def _handle(self, x, which, strip, wave, c):
        p = self.px
        hot = self.drag and self.drag[0] == which
        w = p(3) if hot else p(2)
        self.create_line(x, strip[0] - p(2), x, wave[1] + p(2), fill=c["accent"], width=w)
        tab_w, tab_h = p(12), p(18)
        y = strip[0] + (wave[1] - strip[0]) / 2 - tab_h / 2
        x0, x1 = (x - tab_w, x) if which == "start" else (x, x + tab_w)
        self.create_rectangle(x0, y, x1, y + tab_h, fill=c["accent"], outline="")
        gx = (x0 + x1) / 2
        for dy in (-p(4), 0, p(4)):
            self.create_line(gx - p(2), y + tab_h / 2 + dy, gx + p(2), y + tab_h / 2 + dy, fill="#ffffff")
        label = E.fmt_time(self.ed.start if which == "start" else self.ed.end, ms=True)
        lw = self.font_b.measure(label) + p(10)
        lx = x - lw if which == "start" else x
        lx = max(p(2), min(lx, self.winfo_width() - lw - p(2)))  # keep it inside the canvas at the edges
        ly = wave[1] + p(4)
        self.create_rectangle(lx, ly, lx + lw, ly + p(18), fill=c["accent"], outline="")
        self.create_text(lx + lw / 2, ly + p(9), text=label, fill="#ffffff", font=self.font_b)

    def _playhead(self, c, ruler, wave):
        p = self.px
        x = self.x_of(self.ed.playhead)
        l, r = self.span()
        if not (l - 1 <= x <= r + 1):
            return
        self.create_line(x, ruler[0], x, wave[1], fill=c["text"], width=p(1), tags="ph")
        self.create_polygon(x - p(5), ruler[0], x + p(5), ruler[0], x, ruler[0] + p(7), fill=c["text"],
                            outline="", tags="ph")

    def move_playhead(self):
        """Cheap update while playing: only the playhead moves."""
        self.delete("ph")
        self.delete("ph_over")
        c = {"text": T.pick(T.TEXT)}
        over, ruler, strip, wave = self.rows()
        px_ = self.over_x(self.ed.playhead)
        self.create_line(px_, over[0] + self.px(2), px_, over[1] - self.px(2), fill=c["text"], tags="ph_over")
        self._playhead(c, ruler, wave)

    @staticmethod
    def _tick_step(seconds):
        for s in TICK_STEPS:
            if s >= seconds:
                return s
        return TICK_STEPS[-1]

    # ---- input ---------------------------------------------------------------------------------
    def _target(self, x, y):
        over, ruler, strip, wave = self.rows()
        if y <= over[1] + self.px(4):
            return "overview"
        grab = self.px(9)
        xs, xe = self.x_of(self.ed.start), self.x_of(self.ed.end)
        if strip[0] - grab <= y <= wave[1] + self.px(22):
            ds, de = abs(x - xs), abs(x - xe)
            if min(ds, de) <= grab:
                return "start" if ds < de or (ds == de and x < xs) else "end"
        return "playhead"

    def _hover(self, e):
        if self.drag:
            return
        t = self._target(e.x, e.y)
        self.configure(cursor={"start": "sb_h_double_arrow", "end": "sb_h_double_arrow",
                               "overview": "hand2"}.get(t, ""))

    def _press(self, e):
        self.focus_set()
        what = self._target(e.x, e.y)
        if what == "overview":
            v0, v1 = self.ed.view
            t = self.over_t(e.x)
            if not (v0 <= t <= v1):
                self.ed.set_view(t - (v1 - v0) / 2, t + (v1 - v0) / 2)
            self.drag = ("overview", e.x, self.ed.view)
        elif what in ("start", "end"):
            self.drag = (what, e.x, self.ed.start if what == "start" else self.ed.end)
            self._moved = False  # a click on a handle (or the first click of a double-click) must not move it
            self.ed.begin_handle_drag(what)
        else:
            self.drag = ("playhead",)
            self.ed.set_playhead(self.t_of(e.x), scrub=True)
        self.redraw()

    def _motion(self, e):
        if not self.drag:
            return
        kind = self.drag[0]
        if kind == "overview":
            _k, x0, (v0, v1) = self.drag
            dt = self.over_t(e.x) - self.over_t(x0)
            self.ed.set_view(v0 + dt, v1 + dt)
        elif kind in ("start", "end"):
            _k, x0, t0 = self.drag
            if not self._moved:
                if abs(e.x - x0) < self.px(4):  # a few pixels of a shaky hand aren't a drag (7 s on a 2-hour video)
                    return
                self._moved = True
            fine = bool(e.state & 0x0001)  # Shift: 10x finer
            dt = self.t_of(e.x) - self.t_of(x0)
            self.ed.move_handle(kind, t0 + (dt / 10 if fine else dt))
        else:
            self.ed.set_playhead(self.t_of(min(max(e.x, self.span()[0]), self.span()[1])), scrub=True)

    def _release(self, e):
        if self.drag and self.drag[0] in ("start", "end"):
            self.ed.end_handle_drag(self.drag[0])
        elif self.drag and self.drag[0] == "playhead":
            self.ed.set_playhead(self.ed.playhead, scrub=False)
        self.drag = None
        self.redraw()

    def _double(self, e):
        what = self._target(e.x, e.y)
        if what in ("start", "end"):
            self.ed.zoom_to(what)

    def _wheel(self, e):
        steps = e.delta / 120
        if e.state & 0x0001:  # Shift: pan
            v0, v1 = self.ed.view
            d = -(v1 - v0) * 0.15 * steps
            self.ed.set_view(v0 + d, v1 + d)
        else:
            self.ed.zoom(0.8 ** steps, self.t_of(e.x))


class CutDialog(ctk.CTkToplevel):
    def __init__(self, app, item, on_done, source=None):
        super().__init__(app.root, fg_color=T.BG)
        prepare_dialog(self, app.root, "Cut video")
        self.app, self.item, self.on_done = app, item, on_done
        # sound outputs opened now and kept playing silence, so Play doesn't start on a fresh stream (sound
        # effects like Nahimic sound wrong for a second on one); two: the loop's next pass loads beside this one
        self.outputs = M.SoundOutputs(2)
        self.minsize(1020, 700)
        center_on(self, app.root, 1100, 820)
        info = item.info
        self.dur = float(info.duration or 0)
        cut = item.cut
        self.start, self.end = (cut.start, cut.end) if cut else (0.0, self.dur)
        self.exact = cut.exact if cut else True
        self.playhead = self.start
        self.view = (0.0, max(self.dur, MIN_SPAN))
        self.src = None
        self.src_aspect = 16 / 9
        self.audio = None
        self.audio_note = "Loading sound…"
        self.frames = None
        self.tiles = None
        self.player = None
        self._pending_play = None  # Play was pressed before the video was loaded: what to play then
        self._load_failed = False
        self._tile_photos = OrderedDict()  # (the least recently used go first when there are too many)
        self._frame_photo = None
        self._frame_job = None
        self._tick_job = None
        self._closing = False
        self.audio_only = item.settings.mode == "Audio only"

        wrap = ctk.CTkFrame(self, fg_color="transparent")
        wrap.pack(fill="both", expand=True, padx=20, pady=16)
        wrap.columnconfigure(0, weight=1)
        wrap.rowconfigure(1, weight=1)

        head = ctk.CTkFrame(wrap, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        head.columnconfigure(0, weight=1)
        ctk.CTkLabel(head, text="Cut the start and end", font=T.font(20, "bold"), text_color=T.TEXT,
                     anchor="w").grid(row=0, column=0, sticky="ew")
        title = info.title if len(info.title) <= 90 else info.title[:89] + "…"
        ctk.CTkLabel(head, text=f"{title}  ·  {E.fmt_time(self.dur)}", font=T.font(13), text_color=T.MUTED,
                     anchor="w").grid(row=1, column=0, sticky="ew")

        # preview
        self.preview = tk.Canvas(wrap, bg="#000000", highlightthickness=0, bd=0, height=300)
        self.preview.grid(row=1, column=0, sticky="nsew")
        self.preview.bind("<Configure>", lambda e: self._preview_resized())
        self.preview.bind("<Button-1>", lambda e: self.toggle_play())

        # transport
        bar = ctk.CTkFrame(wrap, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(10, 6))
        small = dict(kind="secondary", height=34, font=T.font(13))
        ic = dict(text="", width=40, height=34, kind="secondary")
        self._icons = {n: icon(n, 16, T.TEXT) for n in ("to_start", "prev", "next", "to_end")}
        self._icons["play"], self._icons["pause"] = icon("play", 14, "#ffffff"), icon("pause", 14, "#ffffff")
        for n in ("vol0", "vol1", "vol2", "mute"):
            self._icons[n] = icon(n, 20, T.MUTED)
        transport = [("to_start", lambda: self.set_playhead(self.start), "Go to the start of the cut (Home)"),
                     ("prev", lambda: self.step(-1 / self.fps()), "One frame back (←)")]
        for n, cmd, _tip in transport:
            button(bar, command=cmd, image=self._icons[n], **ic).pack(side="left", padx=(0 if n == "to_start" else 6, 0))
        self.play_btn = button(bar, "Play", self.toggle_play, kind="primary", height=34, width=100,
                               image=self._icons["play"], compound="left", font=T.font(14, "bold"))
        self.play_btn.pack(side="left", padx=(6, 0))
        button(bar, command=lambda: self.step(1 / self.fps()), image=self._icons["next"], **ic).pack(side="left",
                                                                                                     padx=(6, 0))
        button(bar, command=lambda: self.set_playhead(self.end), image=self._icons["to_end"], **ic).pack(
            side="left", padx=(6, 0))
        self._icons["loop_off"], self._icons["loop_on"] = icon("loop", 18, T.MUTED), icon("loop", 18, "#ffffff")
        self.loop = bool(getattr(app, "preview_loop", False))
        self.loop_btn = button(bar, command=self.toggle_loop, **ic)
        self.loop_btn.pack(side="left", padx=(6, 0))
        self._show_loop()
        self._next = None  # the next loop pass, loading ahead
        self.time_label = ctk.CTkLabel(bar, text="", font=T.font(15, "bold"), text_color=T.TEXT)
        self.time_label.pack(side="left", padx=(14, 0))
        self.status = ctk.CTkLabel(bar, text="", font=T.font(13), text_color=T.MUTED, anchor="w")
        self.status.pack(side="left", padx=(16, 0))
        button(bar, "Play the end", self.preview_end, width=118, **small).pack(side="right")
        self.volume = tk.DoubleVar(value=getattr(app, "preview_volume", 80))
        vol = ctk.CTkFrame(bar, fg_color="transparent")
        vol.pack(side="right", padx=(0, 14))
        self.vol_icon = ctk.CTkLabel(vol, text="", image=self._icons["vol2"], width=26, cursor="hand2")
        self.vol_icon.pack(side="left")
        self.vol_icon.bind("<Button-1>", lambda e: self._toggle_mute())
        ctk.CTkSlider(vol, from_=0, to=100, variable=self.volume, width=110, height=16,
                      command=self._volume_changed, button_color=T.ACCENT, button_hover_color=T.ACCENT_HOVER,
                      progress_color=T.ACCENT, fg_color=T.FIELD_HOVER).pack(side="left", padx=(2, 0))
        self._volume_changed(self.volume.get())
        button(bar, "Play the start", self.preview_start, width=126, **small).pack(side="right", padx=(0, 6))

        # timeline
        tl_box = ctk.CTkFrame(wrap, fg_color=T.SURFACE, corner_radius=12, border_width=1, border_color=T.BORDER)
        tl_box.grid(row=3, column=0, sticky="ew")
        tl_box.columnconfigure(0, weight=1)
        self.timeline = Timeline(tl_box, self)
        self.timeline.grid(row=0, column=0, sticky="ew", padx=4, pady=(6, 2))
        zoom = ctk.CTkFrame(tl_box, fg_color="transparent")
        zoom.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 8))
        tiny = dict(kind="ghost", height=28, font=T.font(13))
        ctk.CTkLabel(zoom, text="Zoom", font=T.font(12), text_color=T.MUTED).pack(side="left", padx=(0, 4))
        self.zoom_btns = [  # usable once the video has loaded
            button(zoom, "Whole video", self.zoom_fit, width=104, **tiny),
            button(zoom, "Around start", lambda: self.zoom_to("start"), width=104, **tiny),
            button(zoom, "Around end", lambda: self.zoom_to("end"), width=98, **tiny),
            button(zoom, "−", lambda: self.zoom(1.6), width=30, **tiny),
            button(zoom, "+", lambda: self.zoom(1 / 1.6), width=30, **tiny)]
        for i, b in enumerate(self.zoom_btns):
            b.configure(state="disabled", text_color_disabled=T.FAINT)
            b.pack(side="left", padx=(6 if i == 3 else 0, 0))
        ctk.CTkLabel(zoom, text="Wheel: zoom  ·  Shift+wheel: scroll  ·  ←/→: frame  ·  Space: play",
                     font=T.font(12), text_color=T.FAINT).pack(side="right")

        # cut fields
        row = ctk.CTkFrame(wrap, fg_color="transparent")
        row.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        # packed first, so a long result text can't squeeze them
        button(row, "Reset", self.reset, kind="ghost", height=34, width=70).pack(side="right")
        self.silence_btn = button(row, "Trim silence", self.trim_silence, kind="secondary", height=34, width=120, font=T.font(13))
        self.silence_btn.pack(side="right", padx=(6, 6))
        self.silence_btn.configure(state="disabled")
        self.start_entry = self._time_field(row, "Start", "start")
        button(row, "Mark start  (I)", lambda: self.set_handle_at_playhead("start"), kind="secondary",
               height=34, width=150, font=T.font(13), image=icon("mark_in", 15, T.TEXT), compound="left").pack(
            side="left", padx=(6, 18))
        self.end_entry = self._time_field(row, "End", "end")
        button(row, "Mark end  (O)", lambda: self.set_handle_at_playhead("end"), kind="secondary",
               height=34, width=150, font=T.font(13), image=icon("mark_out", 15, T.TEXT), compound="left").pack(
            side="left", padx=(6, 18))
        self.length_label = ctk.CTkLabel(row, text="", font=T.font(12), text_color=T.MUTED, justify="left", anchor="w")
        self.length_label.pack(side="left")

        # precision + actions
        foot = ctk.CTkFrame(wrap, fg_color="transparent")
        foot.grid(row=5, column=0, sticky="ew", pady=(14, 0))
        foot.columnconfigure(2, weight=1)
        if not self.audio_only:
            self.precision = ctk.CTkSegmentedButton(
                foot, values=["Exact", "Fast"], command=self._precision_changed, font=T.font(13), height=32,
                corner_radius=8, fg_color=T.FIELD, unselected_color=T.FIELD, unselected_hover_color=T.FIELD_HOVER,
                selected_color=T.ACCENT, selected_hover_color=T.ACCENT_HOVER, text_color=T.TEXT)
            self.precision.set("Exact" if self.exact else "Fast")
            self.precision.grid(row=0, column=0, padx=(0, 10))
        self.precision_help = ctk.CTkLabel(foot, text="", font=T.font(12), text_color=T.MUTED, anchor="w",
                                           justify="left", wraplength=470)
        self.precision_help.grid(row=0, column=1, sticky="w")
        if item.cut is not None:
            button(foot, "Remove cut", self.remove_cut, kind="danger", height=36, width=100).grid(row=0, column=3,
                                                                                                padx=(0, 8))
        button(foot, "Cancel", self.close, kind="ghost", height=36, width=80).grid(row=0, column=4, padx=(0, 8))
        self.save_btn = button(foot, "Save cut", self.save, kind="primary", height=36, width=110)
        self.save_btn.grid(row=0, column=5)

        self._precision_changed(None)
        self.update_fields()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda e: self.close())
        self.bind("<KeyPress>", self._key)
        for ev in ("<Motion>", "<KeyPress>", "<ButtonPress>", "<MouseWheel>"):
            self.bind(ev, lambda e: self.outputs.wake(), add="+")
        self._show_message("Loading video…")
        show_dialog(self)
        self.after(50, lambda: self._load(source))

    # ---- loading -----------------------------------------------------------------------------------
    def _load(self, source):
        if source is not None:
            self._source_ready(source)
            return

        def work():
            try:
                # (cancelled when the window closes: a preview copy being made stops, and its file goes)
                src = M.fetch_source(self.item.info.url, lambda: self._closing,
                                     getattr(self.item.settings, "audio_lang", None))
            except Exception as ex:
                self.app.call_soon(self._source_failed, E.clean_error(ex))
                return
            self.app.call_soon(self._source_ready, src)
        threading.Thread(target=work, daemon=True, name="cut-source").start()

    def _source_failed(self, message):
        if self._closing:
            return
        self._load_failed = True
        self._cancel_pending_play()
        self.audio_note = ""
        if self.dur <= 0:  # the read that just ran may have found the length
            raw = E.cached_read(self.item.info.url)
            found = float(raw.get("duration") or 0) if isinstance(raw, dict) else 0.0
            if found > 0:
                if not self.item.info.full:
                    self.app._info_known(self.item, E.video_info(raw, self.item.info.url))
                self.dur = found
                if self.end <= self.start:
                    self.end = self.dur
                self.view = (0.0, max(self.dur, MIN_SPAN))
                self.update_fields()
        # (with no length at all, no time can be typed: don't say it can)
        hint = "\nYou can still type the start and end times." if self.dur > 0 else ""
        self._show_message(f"Couldn't load the preview: {message}{hint}")
        self.timeline.redraw()

    def _source_ready(self, src):
        if self._closing:
            return
        self.src = src
        raw = None if self.item.info.full else E.cached_read(self.item.info.url)
        if raw is not None:  # a playlist video: loading the preview told the rest about it
            self.app._info_known(self.item, E.video_info(raw, self.item.info.url))
        if src.duration and src.duration != self.dur:  # the exact length
            at_end = self.end >= self.dur - 0.0005  # (the end isn't cut)
            self.dur = src.duration
            self.end = self.dur if at_end else min(self.end, self.dur)
            self.start = max(0.0, min(self.start, self.end - MIN_CUT))
            self.playhead = min(self.playhead, self.dur)
        self.src_aspect = src.aspect
        self.frames = M.FrameGrabber(src, self.app.call_soon)
        self.tiles = M.TileLoader(src, self.app.call_soon)
        self.audio = M.AudioTrack(src, self.app.call_soon, self._audio_progress)
        self.view = (0.0, max(self.dur, MIN_SPAN))
        for b in self.zoom_btns:
            b.configure(state="normal")
        self.update_fields()
        self.request_frame()
        self.timeline.redraw()
        self._run_pending_play()

    def _audio_progress(self, kind, frac):
        if self._closing:
            return
        if kind == "download":
            self.audio_note = f"Loading sound…  {frac * 100:.0f}%"
        elif kind == "waveform":
            self.audio_note = ""
        elif kind == "done":
            self.audio_note = ""
            self.silence_btn.configure(state="normal")
        elif kind == "error":
            self.audio_note = self.audio.error if self.audio else "No sound"
        self.timeline.schedule()

    def fps(self):
        return self.src.fps if self.src else 30.0

    # ---- frames ------------------------------------------------------------------------------------
    def tile(self, t, size):
        if self.tiles is None:
            return None
        key = (self.tiles.key(t), size)
        photo = self._tile_photos.get(key)
        if photo is not None:
            self._tile_photos.move_to_end(key)
            return photo
        v0, v1 = self.view
        img = self.tiles.get(t, size, self.timeline.schedule, lambda t=t: self.view[0] - 1 <= t <= self.view[1] + 1)
        if img is None:
            return None
        photo = ImageTk.PhotoImage(img, master=self)
        self._tile_photos[key] = photo
        while len(self._tile_photos) > 600:  # (the oldest: not the tiles being drawn right now)
            self._tile_photos.popitem(last=False)
        return photo

    def _preview_size(self):
        w, h = max(64, self.preview.winfo_width()), max(36, self.preview.winfo_height())
        if w / h > self.src_aspect:
            w = int(h * self.src_aspect)
        else:
            h = int(w / self.src_aspect)
        return w - w % 2, h - h % 2

    def _preview_resized(self):
        self._center_preview()
        if self._frame_job:
            self.after_cancel(self._frame_job)
        self._frame_job = self.after(150, self.request_frame)

    def request_frame(self):
        self._frame_job = None
        if self.frames is None or (self.player is not None):
            return
        self.frames.request(self.playhead, self._preview_size(), self._frame_ready)

    FALLBACK_MAX = 120 * 1024 * 1024  # download the preview stream instead when it's at most this big

    def _frame_ready(self, t, img):
        if self._closing or self.player is not None:
            return
        if img is None:
            if not getattr(self, "_fallback_tried", False) and self.src and self.src.video.startswith("http"):
                self._fallback_tried = True
                self._start_fallback()
            elif not getattr(self, "_fallback_running", False):
                self._show_message("Couldn't load this frame")
            return
        self._show_image(img)

    def _start_fallback(self):
        """Streaming didn't work: fetch the small preview file if it's small enough, else go without."""
        size = self.src.video_size or 0
        if not size or size > self.FALLBACK_MAX:
            self._show_message("The preview can't be streamed for this video, and it's too big to download "
                               "just for a preview.\nThe timeline and the time boxes still work.")
            return
        self._fallback_running = True
        self._show_message(f"Streaming didn't work; downloading a small preview copy "
                           f"({E.fmt_bytes(size)})…")
        path = M.temp_path(".video")
        self._fallback_path = path

        def work():
            try:
                M.fetch_to_file(self.src.video, self.src.headers, path, size,
                                lambda f: self.app.call_soon(self._fallback_progress, f), lambda: not self._closing,
                                relink=self.src.relink, limit=max(self.FALLBACK_MAX, 2 * size))
            except Exception as ex:
                M.remove_now(path)
                self.app.call_soon(self._fallback_done, None, E.clean_error(ex))
                return
            if self._closing:  # (the window closed meanwhile: this file is the worker's to delete)
                M.remove_now(path)
                return
            self.app.call_soon(self._fallback_done, path, None)
        threading.Thread(target=work, daemon=True, name="cut-fallback").start()

    def _fallback_progress(self, f):
        if not self._closing:
            self._show_message(f"Downloading a small preview copy…  {f * 100:.0f}%")

    def _fallback_done(self, path, error):
        self._fallback_running = False
        if self._closing:
            return
        if path is None:
            self._cancel_pending_play()
            self._show_message(f"No preview: {error}\nThe timeline and the time boxes still work.")
            return
        self.src.video = path  # (the headers stay: the sound may still be streamed)
        self.request_frame()
        self._run_pending_play()

    def _show_image(self, img):
        c = self.preview
        cx, cy = c.winfo_width() / 2, c.winfo_height() / 2
        photo = getattr(self, "_frame_photo", None)
        try:
            if photo is not None and (photo.width(), photo.height()) == img.size and c.find_withtag("frame"):
                photo.paste(img)  # reuse the image: about half the cost of a new one each frame
                if c.find_withtag("msg"):
                    c.delete("msg")
                c.coords("frame", cx, cy)
                return
            self._frame_photo = ImageTk.PhotoImage(img, master=self)
        except tk.TclError:
            return
        c.delete("all")
        c.create_image(cx, cy, image=self._frame_photo, tags="frame")

    def _show_message(self, text):
        c = self.preview
        c.delete("msg")
        c.create_rectangle(0, 0, 0, 0, fill="#000000", width=0, tags=("msg", "msgbox"))  # readable over a frame too
        c.create_text(0, 0, text=text, fill="#c8c8d0", font=(T.FAMILY, 13), justify="center", tags=("msg", "msgtext"))
        self._center_preview()

    def _center_preview(self):
        """Put the picture and the message in the middle (the first message is set before the window has a size)."""
        c = self.preview
        w, h = c.winfo_width(), c.winfo_height()
        c.coords("frame", w / 2, h / 2)
        if c.find_withtag("msgtext"):
            c.itemconfigure("msgtext", width=max(100, w - 60))
            c.coords("msgtext", w / 2, h / 2)
            x0, y0, x1, y1 = c.bbox("msgtext")
            c.coords("msgbox", x0 - 14, y0 - 8, x1 + 14, y1 + 8)

    def _scrub_preview(self):
        """While dragging: the storyboard frame right away (exact frame follows when the mouse rests)."""
        if self.tiles is None or self.src is None or self.src.storyboard is None:
            return  # (without a storyboard each picture would be an ffmpeg start per 0.1 s passed over: the exact
            #         frame follows when the mouse rests, and the newest request wins there)
        size = self._preview_size()
        t = self.playhead
        img = self.tiles.cache.get((self.tiles.key(t), (size[0] // 4, size[1] // 4)))
        if img is None:
            self.tiles.get(t, (size[0] // 4, size[1] // 4), lambda: None,
                           lambda t=t: abs(self.playhead - t) < 0.5 and not self._closing)
        else:
            self._show_image(img.resize(size))

    # ---- state changes -------------------------------------------------------------------------------
    def snap(self, t):
        t = max(0.0, min(self.dur, t))
        if t >= self.dur - 0.5 / self.fps():  # the very end isn't always on a frame
            return self.dur
        return min(self.dur, round(t * self.fps()) / self.fps()) if self.src else round(t, 3)

    def set_playhead(self, t, scrub=False):
        if self.player is not None:
            self.stop()
        self.playhead = self.snap(t)
        self._follow(self.playhead)
        self.update_time()
        self.timeline.schedule()
        if scrub:
            self._scrub_preview()
            if self._frame_job:
                self.after_cancel(self._frame_job)
            self._frame_job = self.after(120, self.request_frame)
        else:
            self.request_frame()

    def step(self, dt):
        self.set_playhead(self.playhead + dt)

    def _follow(self, t):
        v0, v1 = self.view
        if not (v0 <= t <= v1):
            span = v1 - v0
            self.set_view(t - span * 0.2, t + span * 0.8)

    def begin_handle_drag(self, which):
        if self.player is not None:
            self.stop()

    def move_handle(self, which, t):
        t = self.snap(t)
        if which == "start":
            self.start = max(0.0, min(t, self.end - MIN_CUT))
            self.playhead = self.start
        else:
            self.end = min(self.dur, max(t, self.start + MIN_CUT))
            self.playhead = self.end
        self.update_fields()
        self.timeline.schedule()
        self._scrub_preview()
        if self._frame_job:
            self.after_cancel(self._frame_job)
        self._frame_job = self.after(120, self.request_frame)

    def end_handle_drag(self, which):
        self.request_frame()

    def set_handle_at_playhead(self, which):
        if which == "start":
            if self.playhead >= self.end - MIN_CUT:
                self._flash("The start must be before the end", T.WARN)
                return
            self.start = self.playhead
        else:
            if self.playhead <= self.start + MIN_CUT:
                self._flash("The end must be after the start", T.WARN)
                return
            self.end = self.playhead
        self.update_fields()
        self.timeline.schedule()

    def set_view(self, v0, v1):
        if self.src is None:  # no zooming or scrolling the timeline before the video has loaded
            return
        span = max(MIN_SPAN, min(v1 - v0, max(self.dur, MIN_SPAN)))
        v0 = max(0.0, min(v0, max(self.dur, MIN_SPAN) - span))
        self.view = (v0, v0 + span)
        self.timeline.schedule()

    def zoom(self, factor, center=None):
        v0, v1 = self.view
        c = self.playhead if center is None else center
        span = (v1 - v0) * factor
        frac = (c - v0) / (v1 - v0) if v1 > v0 else 0.5
        self.set_view(c - span * frac, c - span * frac + span)

    def zoom_fit(self):
        self.set_view(0, self.dur)

    def zoom_to(self, which):
        if self.src is None:
            return
        t = self.start if which == "start" else self.end
        self.set_view(t - 5, t + 5)
        self.set_playhead(t)

    def reset(self):
        self.start, self.end = 0.0, self.dur
        self.update_fields()
        self.timeline.schedule()

    def trim_silence(self):
        found = self.audio.find_sound() if self.audio else None
        if not found:
            self._flash("No sound found to trim to", T.WARN)
            return
        first, last = found
        self.start = self.snap(max(0.0, first - 0.15))
        self.end = self.snap(min(self.dur, last + 0.25))
        self.update_fields()
        self.set_playhead(self.start)
        cut = self.start + (self.dur - self.end)
        self._flash(f"Silence trimmed: {E.fmt_time(self.start, True)} at the start, "
                    f"{E.fmt_time(self.dur - self.end, True)} at the end" if cut > 0.05 else
                    "There's no silence at the start or end", T.SUCCESS)

    def _precision_changed(self, value):
        if self.audio_only:
            self.precision_help.configure(text="Audio cuts are always exact.")
            return
        self.exact = self.precision.get() == "Exact"
        self.precision_help.configure(
            text="Starts on the exact frame. The video is re-encoded after downloading, which takes a while for "
                 "long videos." if self.exact else
                 "No re-encoding, so it's quick, but the video starts at the keyframe before the start "
                 "(usually up to a few seconds earlier).")

    def _flash(self, text, color):
        self.status.configure(text=text, text_color=color)
        if getattr(self, "_flash_job", None):
            self.after_cancel(self._flash_job)
        self._flash_job = self.after(5000, lambda: self.status.configure(text=""))

    # ---- fields ------------------------------------------------------------------------------------
    def _time_field(self, parent, label, which):
        ctk.CTkLabel(parent, text=label, font=T.font(13), text_color=T.MUTED).pack(side="left", padx=(0, 6))
        e = ctk.CTkEntry(parent, width=118, height=32, corner_radius=8, border_width=1, border_color=T.FIELD,
                         fg_color=T.FIELD, text_color=T.TEXT, font=T.font(14), justify="center")
        e.pack(side="left")
        click_anywhere(e)
        e.bind("<Return>", lambda ev: (self._typed(which), "break")[1])
        e.bind("<FocusOut>", lambda ev: self._typed(which, revert=True))
        e.bind("<KeyRelease>", lambda ev: self._check_typed(which))
        return e

    def _check_typed(self, which):
        e = self.start_entry if which == "start" else self.end_entry
        t = E.parse_time(e.get())
        # (a start after the present end is fine: typing the start first is how a cut moves to a later part, and
        # _typed takes the end along)
        ok = t is not None and (0 <= t <= self.dur - MIN_CUT + 1e-6 if which == "start"
                                else MIN_CUT - 1e-6 <= t <= self.dur + 1e-6)
        e.configure(border_color=T.FIELD if ok else T.ERROR)
        if not ok:
            if t is None:
                msg = "Type a time like 1:23.5 or 1:02:03"
            elif which == "start":
                msg = f"The start must be at least {MIN_CUT:g} s before the end of the video"
            else:
                msg = f"The end must be at least {MIN_CUT:g} s into the video and at most {E.fmt_time(self.dur, True)}"
            self.status.configure(text=msg, text_color=T.ERROR)
        else:
            self.status.configure(text="")
        return t if ok else None

    def _typed(self, which, revert=False):
        t = self._check_typed(which)
        if t is None:
            if revert:
                self.update_fields()
                self.status.configure(text="")
            return
        length = max(MIN_CUT, self.end - self.start)
        if which == "start":
            self.start = self.snap(t)
            if self.end < self.start + MIN_CUT:  # moved past the end: the cut keeps its length (as far as it fits)
                self.end = self.snap(min(self.dur, self.start + length))
                self.start = max(0.0, min(self.start, self.end - MIN_CUT))
        else:
            self.end = self.snap(t)
            if self.start > self.end - MIN_CUT:
                self.start = self.snap(max(0.0, self.end - length))
                self.end = min(self.dur, max(self.end, self.start + MIN_CUT))
        self.update_fields()
        self.set_playhead(self.start if which == "start" else self.end)

    def update_fields(self):
        for e, v in ((self.start_entry, self.start), (self.end_entry, self.end)):
            if self.focus_get() is not e._entry:
                e.delete(0, "end")
                e.insert(0, E.fmt_time(v, ms=True))
            e.configure(border_color=T.FIELD)
        removed = self.start + (self.dur - self.end)
        self.length_label.configure(text=f"Result: {E.fmt_time(self.end - self.start, True)}"
                                    + (f"\n{E.fmt_time(removed, True)} removed" if removed > 0.0005 else ""))
        self.update_time()

    def update_time(self):
        self.time_label.configure(text=f"{E.fmt_time(self.playhead, True)}  /  {E.fmt_time(self.dur, True)}")

    def _volume_changed(self, value):
        v = float(value)
        self.app.preview_volume = v
        self.vol_icon.configure(image=self._icons["mute" if v < 1 else "vol0" if v < 34 else "vol1" if v < 67 else "vol2"])
        for p in (self.player, getattr(self, "_next", None)):
            if p is not None:
                p.set_volume(v / 100)

    def _toggle_mute(self):
        if self.volume.get() >= 1:
            self._unmuted = self.volume.get()
            self.volume.set(0)
        else:
            self.volume.set(getattr(self, "_unmuted", 80))
        self._volume_changed(self.volume.get())

    # ---- playback ----------------------------------------------------------------------------------
    def toggle_play(self):
        if self.player is not None or self._pending_play is not None:
            self.stop()
        else:
            self._play_when_ready(self._play_from_playhead)

    def _play_from_playhead(self):
        """Up to the end marker; from the marker on (to hear past it), up to the end of the video. A few frames
        before the marker counts as on it: there'd be nothing to hear."""
        before_end = self.playhead < self.end - 0.25 and self.end < self.dur - 0.0005
        self.play(self.playhead, self.end if before_end else None)

    def preview_start(self):
        self._play_when_ready(lambda: self.play(self.start, self.end))

    def preview_end(self):
        self._play_when_ready(lambda: self.play(max(self.start, self.end - PREVIEW_SECONDS), self.end))

    # ---- loop -----------------------------------------------------------------------------------------
    def toggle_loop(self):
        self.loop = not self.loop
        if not self.loop:
            self._drop_next()
        self.app.preview_loop = self.loop
        self.app.save()
        self._show_loop()

    def _show_loop(self):
        on = self.loop
        self.loop_btn.configure(image=self._icons["loop_on" if on else "loop_off"],
                                fg_color=T.ACCENT if on else T.FIELD, hover_color=T.ACCENT_HOVER if on else T.FIELD_HOVER)

    def _loop_span(self):
        """Where the next pass plays: from the start marker to the end marker, as they are now (whichever button
        started playing)."""
        return self.start, self.end

    def _prepare_loop(self):
        """Start loading the next pass while this one plays its last second, so the loop goes on without a pause."""
        if self._next is not None or self.src is None:
            return
        t0, t1 = self._loop_span()
        audio_path = self.audio.path if (self.audio and self.audio.done and self.audio.path) else None
        self._next = M.Player(self.src, audio_path, t0, t1, self._preview_size(), self.volume.get() / 100,
                              outputs=self.outputs)

    def _drop_next(self):
        if self._next is not None:
            self._next.stop()
            self._next = None

    def _loop_again(self):
        """Loop is on and playback reached its end: the next pass, ready if it was prepared for these markers."""
        nxt, self._next = self._next, None
        t0, t1 = self._loop_span()
        if nxt is None or abs(nxt.t0 - t0) > 0.0005 or abs(nxt.t1 - t1) > 0.0005 or nxt.error:
            if nxt is not None:
                nxt.stop()
            self.play(t0, t1)
            return
        self.player.stop()
        self.player = nxt
        self.playhead = t0
        self._last_ui = 0.0
        self._tick()

    def _play_when_ready(self, start):
        """Play now, or as soon as the video has loaded (no second click needed)."""
        if self._load_failed:
            return
        if self.src is None or getattr(self, "_fallback_running", False):
            self._pending_play = start
            self._set_play_button(True)
            self.status.configure(text="Loading…", text_color=T.MUTED)
        else:
            start()

    def _run_pending_play(self):
        start, self._pending_play = self._pending_play, None
        if start is not None:
            self.status.configure(text="")
            start()

    def _cancel_pending_play(self):
        if self._pending_play is not None:
            self._pending_play = None
            self.status.configure(text="")
            self._set_play_button(False)

    def _set_play_button(self, playing):
        self.play_btn.configure(text="Pause" if playing else "Play", image=self._icons["pause" if playing else "play"])

    def play(self, t0, t1):
        if self.src is None:
            return
        self.stop()
        if t0 >= self.dur - 0.25:  # at the very end (often past the last picture): from the start marker
            t0 = self.start
        # the local copy once it's loaded (instant seeking), streamed sound until then
        audio_path = self.audio.path if (self.audio and self.audio.done and self.audio.path) else None
        self.playhead = t0
        self.player = M.Player(self.src, audio_path, t0, t1, self._preview_size(), self.volume.get() / 100,
                               outputs=self.outputs)
        self._set_play_button(True)
        self._shown_buffering = None
        self._last_ui = 0.0
        self._tick()

    def _tick(self):
        self._tick_job = None
        p = self.player
        if p is None or self._closing:
            return
        p.update()
        frame = p.frame_due()
        if frame is not None:
            self._show_image(frame[1])
        if p.buffering != self._shown_buffering:
            self._shown_buffering = p.buffering
            self.status.configure(text="Loading…" if p.buffering else "", text_color=T.MUTED)
        if p.sound_error and not getattr(p, "_told", False):  # (the sound device stopped: the picture goes on)
            p._told = True
            self._flash(p.sound_error, T.WARN)
        now = time.perf_counter()
        if frame is not None or now - self._last_ui > 0.05:  # playhead / time text: with frames, ~20x a second
            self._last_ui = now
            self.playhead = p.position()
            self._follow(self.playhead)
            self.timeline.move_playhead()
            self.update_time()
        if self.loop and self._next is None and not p.error and p.t1 - self.playhead < 1.0 \
                and self.end - self.start >= 0.1 and p.t1 >= self.end - 0.0005:
            self._prepare_loop()
        if p.finished():
            lost = p.error
            if not lost and p.t1 - self.playhead < 0.3:  # played to its end: stand on it, not a frame or two short
                self.playhead = p.t1
            if not lost and self.loop and self.end - self.start >= 0.1:
                self._loop_again()
                return
            self.stop()
            if lost:
                self._flash(f"{lost}. Press Play to try again.", T.WARN)
            return
        # wake up right when the next frame is due instead of polling on a fixed beat
        self._tick_job = self.after(max(1, min(15, int(p.next_due_in() * 1000))), self._tick)

    def stop(self):
        if self._tick_job is not None:  # (one tick chain only: play() after stop() starts its own)
            self.after_cancel(self._tick_job)
            self._tick_job = None
        self._cancel_pending_play()
        self._drop_next()
        if self.player is not None:
            self.player.stop()
            self.player = None
            if getattr(self, "_shown_buffering", None):
                self.status.configure(text="")
            self._shown_buffering = None
            self.playhead = self.snap(self.playhead)
            self.update_time()
            self._set_play_button(False)
            self.timeline.schedule()
            self.request_frame()

    # ---- keys ---------------------------------------------------------------------------------------
    def _key(self, e):
        focus = self.focus_get()
        if isinstance(focus, tk.Entry):
            return
        ctrl, shift = bool(e.state & 0x0004), bool(e.state & 0x0001)
        k = e.keysym
        if k in ("Left", "Right"):
            unit = 10 if ctrl else 1 if shift else 1 / self.fps()
            self.step(unit if k == "Right" else -unit)
        elif k == "space":
            self.toggle_play()
        elif k in ("l", "L"):
            self.toggle_loop()
        elif k in ("i", "I", "bracketleft"):
            self.set_handle_at_playhead("start")
        elif k in ("o", "O", "bracketright"):
            self.set_handle_at_playhead("end")
        elif k == "Home":
            self.set_playhead(0)
        elif k == "End":
            self.set_playhead(self.dur)
        elif k in ("plus", "equal", "KP_Add"):
            self.zoom(1 / 1.6)
        elif k in ("minus", "KP_Subtract"):
            self.zoom(1.6)
        else:
            return
        return "break"

    # ---- finish --------------------------------------------------------------------------------------
    def save(self):
        for which in ("start", "end"):
            e = self.start_entry if which == "start" else self.end_entry
            if E.fmt_time(self.start if which == "start" else self.end, ms=True) != e.get().strip():
                if self._check_typed(which) is None:
                    return
                self._typed(which)
        whole = self.start <= 0.0005 and self.end >= self.dur - 0.0005
        cut = None if whole else E.Cut(round(self.start, 3), round(self.end, 3), self.exact)
        self.close()
        self.on_done(self.item, cut)

    def remove_cut(self):
        self.close()
        self.on_done(self.item, None)

    def close(self):
        if self._closing:
            return
        self._closing = True
        self.stop()
        self.outputs.close()
        for part in (self.frames, self.tiles, self.audio):
            if part is not None:
                part.close()
        if self.src is not None:
            self.src.close()  # (the relay lets go of its streams, and the Source with them)
        if getattr(self, "_fallback_path", None):
            M.remove_later(self._fallback_path)
        self.app.save()  # remembers the preview volume
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


__all__ = ["CutDialog"]
