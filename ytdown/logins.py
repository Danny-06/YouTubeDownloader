"""File > Sign-ins (X, Instagram, TikTok, Facebook, Threads, Twitch, Niconico, Iwara): which browser's sign-ins (or which cookies.txt file) yt-dlp uses for posts
that are shown only to signed-in people. YouTube is never sent them (see engine.login_options)."""
import os
from tkinter import filedialog

import customtkinter as ctk

from . import engine as E
from . import theme as T
from .widgets import Dropdown, button, center_on, prepare_dialog, req_height, show_dialog

FILE = "file"


def choices():
    out = [("", "Don't sign in")]
    for b in E.BROWSERS:
        note = "  (works best)" if b == "Firefox" else ""
        out.append((b, f"My sign-ins in {b}{note}"))
    out.append((FILE, "A cookies.txt file…"))
    return out


def describe(logins):
    if logins.get("file"):
        return f"cookies.txt: {logins['file']}"
    if logins.get("browser"):
        return f"sign-ins in {logins['browser']}"
    return "not signed in"


class LoginsDialog(ctk.CTkToplevel):
    WIDTH = 520

    def __init__(self, parent, logins):
        super().__init__(parent, fg_color=T.BG)
        x = E.site_name("x")  # X, or Twitter with View > Twitter bird and name
        prepare_dialog(self, parent, "Sign-ins")
        self.resizable(False, False)
        self.result = None
        self.file = logins.get("file") or ""
        card = ctk.CTkFrame(self, fg_color="transparent")
        card.pack(fill="both", expand=True, padx=24, pady=(22, 18))
        ctk.CTkLabel(card, text="Sign-ins", font=T.font(17, "bold"), text_color=T.TEXT,
                     anchor="w").pack(fill="x")
        ctk.CTkLabel(card, text=f"Instagram shows most posts, and {x}, TikTok, Facebook, Threads, Twitch, Niconico and Iwara "
                     "some (age-restricted, private, subscribers only), only to people who are signed in. The app can "
                     "use the sign-ins of your browser: be signed in to the site there. "
                     f"They're used for {E.login_site_names()} only, never for YouTube.\n\nChrome and Edge lock their "
                     "sign-ins, so they often can't be read: Firefox works best. Else export a cookies.txt file with "
                     "a browser extension and choose it here.",
                     font=T.font(13), text_color=T.MUTED, anchor="w", justify="left",
                     wraplength=self.WIDTH - 50).pack(fill="x", pady=(6, 14))
        current = FILE if self.file else (logins.get("browser") or "")
        self.pick = Dropdown(card, choices(), current, command=self._changed, width=self.WIDTH - 48, height=34)
        self.pick.pack(fill="x")
        self.file_row = ctk.CTkFrame(card, fg_color="transparent")
        self.file_label = ctk.CTkLabel(self.file_row, text="", font=T.font(12), text_color=T.MUTED, anchor="w",
                                       wraplength=self.WIDTH - 160, justify="left")
        self.file_label.pack(side="left", fill="x", expand=True)
        button(self.file_row, "Choose…", self._choose_file, kind="secondary", width=90).pack(side="right")
        ctk.CTkLabel(card, text="Many downloads from one account in a short time can get the account limited: a "
                     "second account is safer for long lists.", font=T.font(12), text_color=T.FAINT, anchor="w",
                     justify="left", wraplength=self.WIDTH - 50).pack(fill="x", pady=(12, 0))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", pady=(18, 0))
        self.done = button(row, "Done", self._done, kind="primary")
        self.done.pack(side="right", padx=(8, 0))
        button(row, "Cancel", self._cancel, kind="ghost").pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda e: self._cancel())
        self._changed(current, first=True)
        self.update_idletasks()
        center_on(self, parent, self.WIDTH, req_height(self))
        show_dialog(self)

    def _changed(self, value, first=False):
        if value == FILE:
            self.file_row.pack(fill="x", pady=(8, 0), after=self.pick)
            self.file_label.configure(text=self.file or "No file chosen yet.")
            if not self.file and not first:
                self.after(10, self._choose_file)
        else:
            self.file_row.pack_forget()
        self._update_done()

    def _update_done(self):
        ok = self.pick.value != FILE or bool(self.file)
        self.done.configure(state="normal" if ok else "disabled")

    def _choose_file(self):
        path = filedialog.askopenfilename(parent=self, title="Choose a cookies.txt file",
                                          filetypes=[("Cookies file", "*.txt"), ("All files", "*.*")])
        if path:
            self.file = os.path.abspath(path)
            self.file_label.configure(text=self.file)
        self._update_done()

    def _done(self):
        v = self.pick.value
        if v == FILE and not self.file:
            return
        self.result = {"browser": v if v not in ("", FILE) else "", "file": self.file if v == FILE else ""}
        self._close()

    def _cancel(self):
        self.result = None
        self._close()

    def _close(self):
        self.grab_release()
        self.destroy()

    @classmethod
    def ask(cls, parent, logins):
        d = cls(parent, logins)
        parent.wait_window(d)
        return d.result
