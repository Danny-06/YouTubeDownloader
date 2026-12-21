"""The Subtitles window: which languages, in the video and/or as files next to it, and the files' format.

The same window serves a card (the video's own languages) and the defaults (preferred languages, ticked on new videos
that have them). Only subtitles the creator uploaded are offered: YouTube's automatic ones are never downloaded."""

import tkinter as tk

import customtkinter as ctk

from . import engine as E
from . import theme as T
from .widgets import button, center_on, prepare_dialog, req_height, show_dialog, work_area

LIST_ROWS = 8  # languages shown before the list scrolls


def short_codes(codes, n=2):
    """ES, EN +1"""
    shown = ", ".join(c.upper() for c in codes[:n])
    return shown + (f" +{len(codes) - n}" if len(codes) > n else "")


def chosen_languages(s, info):
    """The languages a card will download (None: not known yet, the video hasn't been read)."""
    if not E.wants_subs(s):
        return []
    if info is None or info.subtitles is None:
        return None
    return E.pick_subtitles(s, [c for c, _ in info.subtitles])


def subtitle_files(it):
    """The endings of the subtitle files a card will save next to its file (["en.srt"]), as far as known."""
    s = it.settings
    if s is None or not s.subs_file or s.mode == E.CHAPTERS_ONLY:
        return []
    langs = chosen_languages(s, it.info)
    if langs is None:
        langs = s.subs_prefs or []
    return [f"{lang}.{s.subs_format.lower()}" for lang in langs]


def where_text(s):
    """in the video + .srt files"""
    inside = s.subs_embed and s.mode != "Audio only"
    files = f".{s.subs_format.lower()} files" if s.subs_file else ""
    if inside and files:
        return f"in the video + {files}"
    return "in the video" if inside else files


def subtitles_toggle(it, editable):
    """The card's Subtitles button: (label, highlighted, enabled), or None when it has none (chapters only)."""
    s, info = it.settings, it.info
    if s is None or s.mode == E.CHAPTERS_ONLY:
        return None
    if info is not None and info.subtitles == []:
        return "No subtitles", False, False
    langs = chosen_languages(s, info)
    if langs is None:  # from a playlist, not read yet: the preferred languages it will take if it has them
        langs = list(s.subs_prefs) if E.wants_subs(s) else []
    return (short_codes(langs) if langs else "Subtitles"), bool(langs), editable


def defaults_subtitles_label(s):
    if not (s.subs_prefs and E.wants_subs(s)):
        return "Subtitles: off"
    return f"Subtitles: {short_codes(s.subs_prefs)}, {where_text(s)}"


class SubtitlesDialog(ctk.CTkToplevel):
    """Edits s (a Settings) when Done is pressed. languages: the video's [(code, name)]; None: the defaults (or a
    video not read yet), where the ticked languages are preferences, taken when a video has them."""

    def __init__(self, parent, s, languages=None, heading="", width=460):
        super().__init__(parent, fg_color=T.BG)
        prepare_dialog(self, parent, "Subtitles")
        self.resizable(False, False)
        self.s, self.done = s, False
        prefs = languages is None
        if prefs:
            ticked = set(s.subs_prefs or [])
            known = dict(E.COMMON_LANGUAGES)
            rows = list(E.COMMON_LANGUAGES) + sorted(((c, c) for c in ticked if c not in known), key=lambda r: r[0])
        else:
            ticked = set(E.pick_subtitles(s, [c for c, _ in languages]) if E.wants_subs(s) else
                         (s.subs_langs or E.pick_subtitles(E.Settings(subs_prefs=s.subs_prefs),
                                                           [c for c, _ in languages])))
            rows = sorted(languages, key=lambda r: r[1].lower())
        audio = s.mode == "Audio only"

        card = ctk.CTkFrame(self, fg_color="transparent")
        card.pack(fill="both", expand=True, padx=24, pady=(20, 18))
        ctk.CTkLabel(card, text="Subtitles", font=T.font(17, "bold"), text_color=T.TEXT, anchor="w").pack(fill="x")
        if heading:
            ctk.CTkLabel(card, text=heading, font=T.font(13), text_color=T.MUTED, anchor="w", justify="left",
                         wraplength=width - 50).pack(fill="x", pady=(2, 0))

        def check(master, text, value, enabled=True):
            var = tk.BooleanVar(value=value)
            box = ctk.CTkCheckBox(master, text=text, variable=var, font=T.font(13), text_color=T.TEXT,
                                  text_color_disabled=T.FAINT, checkbox_width=18, checkbox_height=18,
                                  corner_radius=5, border_width=2, fg_color=T.ACCENT, hover_color=T.ACCENT_HOVER,
                                  border_color=T.BORDER_STRONG, state="normal" if enabled else "disabled")
            box.pack(fill="x", anchor="w", pady=2)
            return var, box

        where = ctk.CTkFrame(card, fg_color="transparent")
        where.pack(fill="x", pady=(14, 0))
        self.embed_var, self.embed_box = check(
            where, "In the video file, as tracks the player can switch on" if not audio else
            "In the file (audio files can't hold subtitles)", s.subs_embed and not audio, enabled=not audio)
        self.file_var, _ = check(where, "As files next to it (name.es.srt…)", s.subs_file)

        fr = ctk.CTkFrame(card, fg_color="transparent")
        fr.pack(fill="x", pady=(10, 0))
        ctk.CTkLabel(fr, text="Format", font=T.font(13), text_color=T.MUTED, anchor="w").pack(side="left")
        names = {v: lbl for v, lbl in E.SUBTITLE_FORMATS}
        self.fmt_names = {lbl: v for v, lbl in names.items()}
        self.fmt = ctk.CTkSegmentedButton(fr, values=list(names.values()), font=T.font(12), height=30,
                                          corner_radius=8, fg_color=T.FIELD, unselected_color=T.FIELD,
                                          unselected_hover_color=T.FIELD_HOVER, selected_color=T.ACCENT,
                                          selected_hover_color=T.ACCENT_HOVER, text_color=T.TEXT)
        self.fmt.set(names.get(s.subs_format, names["SRT"]))
        self.fmt.pack(side="left", padx=(12, 0))
        ctk.CTkLabel(card, text="Files are saved in this format; MKV holds it too, MP4 and WebM their own.",
                     font=T.font(12), text_color=T.MUTED, anchor="w", justify="left",
                     wraplength=width - 50).pack(fill="x", pady=(4, 0))

        ctk.CTkLabel(card, text="Preferred languages" if prefs else f"Languages ({len(rows)})", font=T.font(13),
                     text_color=T.MUTED, anchor="w").pack(fill="x", pady=(14, 2))
        listed = min(len(rows), LIST_ROWS) * 28 + 6
        scrolls = len(rows) > LIST_ROWS
        if scrolls:
            box = ctk.CTkScrollableFrame(card, fg_color=T.SURFACE, corner_radius=10, border_width=1,
                                         border_color=T.BORDER, height=listed)
            box._scrollbar.configure(height=0)  # (else it keeps the list at least 200 px high)
        else:  # nothing to scroll
            box = ctk.CTkFrame(card, fg_color=T.SURFACE, corner_radius=10, border_width=1, border_color=T.BORDER)
        box.pack(fill="x")
        self.lang_vars = []
        for code, name in rows:
            var, row_box = check(box, name if name == code else f"{name}   ({code})", code in ticked)
            if not scrolls:
                row_box.pack_configure(padx=10, pady=3)
            self.lang_vars.append((code, var))
        if not rows:
            ctk.CTkLabel(box, text="None to choose", font=T.font(13), text_color=T.MUTED).pack(pady=8)
        note = ("Ticked languages are taken for new videos that have them (es also takes es-419, es-ES…). "
                if prefs else "")
        ctk.CTkLabel(card, text=note + "Only subtitles the creator uploaded: YouTube's automatic ones are never "
                                       "downloaded. With a cut, they're cut too.",
                     font=T.font(12), text_color=T.MUTED, anchor="w", justify="left",
                     wraplength=width - 50).pack(fill="x", pady=(6, 0))
        self.prefs = prefs
        if audio:
            # An audio file can't hold subtitles: ticked languages only get saved as files next to it. (A fixed
            # height, so the window doesn't grow when the warning appears.)
            self.warn = ctk.CTkLabel(card, text="", font=T.font(12), text_color=T.WARN, anchor="w", justify="left",
                                     wraplength=width - 50, height=34)
            self.warn.pack(fill="x", pady=(6, 0))
            for var in [self.file_var] + [v for _, v in self.lang_vars]:
                var.trace_add("write", lambda *a: self._audio_warning())
            self._audio_warning()

        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", pady=(16, 0))
        button(row, "Done", self._done, kind="primary", width=96).pack(side="right", padx=(8, 0))
        button(row, "Cancel", self._close, kind="ghost", width=80).pack(side="right")
        button(row, "None", lambda: [v.set(False) for _, v in self.lang_vars], kind="ghost", width=70).pack(
            side="left")
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda e: self._close())
        self.bind("<Return>", lambda e: self._done())
        self.update_idletasks()
        # a short screen: a shorter list (it scrolls), so the whole window fits above the taskbar
        _l, top, _r, bottom = work_area(parent)
        over = self.winfo_reqheight() - (bottom - top - 60)  # (60: its title bar and a margin)
        if over > 0 and scrolls:
            box.configure(height=max(3 * 28 + 6, listed - over / ctk.ScalingTracker.get_widget_scaling(self)))
        center_on(self, parent, width, req_height(self))
        show_dialog(self)

    def _audio_warning(self):
        """Audio only: languages ticked but "As files next to it" off saves nothing: say so (Done still works)."""
        nothing = not self.file_var.get() and any(v.get() for _, v in self.lang_vars)
        self.warn.configure(text="Audio files can't hold subtitles, so nothing is saved this way. Tick \"As files "
                                 "next to it\" to get them as files." if nothing else "")

    def _done(self):
        s = self.s
        codes = [c for c, v in self.lang_vars if v.get()]
        if s.mode != "Audio only":
            s.subs_embed = bool(self.embed_var.get())
        s.subs_file = bool(self.file_var.get())
        s.subs_format = self.fmt_names.get(self.fmt.get(), "SRT")
        if self.prefs:
            s.subs_prefs = codes
            s.subs_langs = None
        else:
            s.subs_langs = codes
        self.done = True
        self._close()

    def _close(self):
        self.grab_release()
        self.destroy()

    @classmethod
    def ask(cls, parent, s, languages=None, heading=""):
        d = cls(parent, s, languages, heading)
        parent.wait_window(d)
        return d.done
