"""File > Add stream link (m3u8)…, and a stream card's right-click > Stream key and Referer…: the link, a name, the
AES-128 key (hex, or a .key file) for an encrypted stream whose key URL doesn't give it, its IV, and the page to send
as Referer. Kept by engine.set_stream; the queue file keeps them with the card."""
import os
from tkinter import filedialog

import customtkinter as ctk

from . import engine as E
from . import theme as T
from .widgets import button, center_on, click_anywhere, prepare_dialog, req_height, show_dialog


class StreamDialog(ctk.CTkToplevel):
    WIDTH = 540

    def __init__(self, parent, url="", opts=None, editing=False):
        super().__init__(parent, fg_color=T.BG)
        opts = opts or {}
        title = "Stream key and Referer" if editing else "Add stream link (m3u8)"
        prepare_dialog(self, parent, title)
        self.resizable(False, False)
        self.result = None
        card = ctk.CTkFrame(self, fg_color="transparent")
        card.pack(fill="both", expand=True, padx=24, pady=(22, 18))
        ctk.CTkLabel(card, text=title, font=T.font(17, "bold"), text_color=T.TEXT, anchor="w").pack(fill="x")
        ctk.CTkLabel(card, text="An HLS playlist link (.m3u8), as the browser's developer tools show it (Network tab). "
                     "Encrypted streams (AES-128) carry where their key is; when the site doesn't give it out, enter "
                     "the key you have. Streams with DRM (Widevine, FairPlay, PlayReady) can't be downloaded.",
                     font=T.font(13), text_color=T.MUTED, anchor="w", justify="left",
                     wraplength=self.WIDTH - 50).pack(fill="x", pady=(6, 12))
        self.link = self._field(card, "Link", url, "https://…/index.m3u8")
        if editing:
            self.link.configure(state="disabled")
        self.name = self._field(card, "Name (optional)", opts.get("name", ""), "taken from the link when empty")
        self.key = self._field(card, "Key (optional)", opts.get("key", ""), "32 hex digits, or choose a .key file",
                               browse=self._choose_key)
        self.iv = self._field(card, "IV (optional)", opts.get("iv", ""), "only if the playlist has none")
        self.referer = self._field(card, "Referer (optional)", opts.get("referer", ""),
                                   "the page the video plays on, for sites that refuse other requests")
        self.error = ctk.CTkLabel(card, text="", font=T.font(12), text_color=T.ERROR, anchor="w", justify="left",
                                  wraplength=self.WIDTH - 50)
        self.error.pack(fill="x", pady=(6, 0))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", pady=(10, 0))
        button(row, "Save" if editing else "Add", self._done, kind="primary").pack(side="right", padx=(8, 0))
        button(row, "Cancel", self._cancel, kind="ghost").pack(side="right")
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda e: self._cancel())
        self.bind("<Return>", lambda e: self._done())
        self.update_idletasks()
        center_on(self, parent, self.WIDTH, req_height(self))
        first = self.name if editing else self.link
        first.focus_set()
        show_dialog(self, focus=first)  # the dialog's own focus_force would leave the focus on the window

    def _field(self, card, label, value, hint, browse=None):
        ctk.CTkLabel(card, text=label, font=T.font(12, "bold"), text_color=T.MUTED, anchor="w").pack(fill="x",
                                                                                                      pady=(6, 2))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x")
        e = ctk.CTkEntry(row, height=32, corner_radius=8, border_width=1, border_color=T.FIELD, fg_color=T.FIELD,
                         text_color=T.TEXT, font=T.font(13), placeholder_text=hint)
        e.pack(side="left", fill="x", expand=True)
        if value:
            e.insert(0, value)
        click_anywhere(e)
        if browse:
            button(row, "Choose…", browse, kind="secondary", width=90, height=32).pack(side="right", padx=(8, 0))
        return e

    def _choose_key(self):
        path = filedialog.askopenfilename(parent=self, title="Choose the stream's key file",
                                          filetypes=[("Key file", "*.key *.bin *.txt"), ("All files", "*.*")])
        if not path:
            return
        try:
            key = E.parse_key(os.path.abspath(path))
        except (ValueError, OSError) as ex:
            self.error.configure(text=str(ex))
            return
        self.key.delete(0, "end")
        self.key.insert(0, key)
        self.error.configure(text="")

    def _done(self):
        url = self.link.get().strip()
        if not url.lower().startswith(("http://", "https://")):
            self.error.configure(text="The link must start with http:// or https://.")
            return
        referer = self.referer.get().strip()
        if referer and not referer.lower().startswith(("http://", "https://")):
            self.error.configure(text="The Referer is a page's address: it starts with http:// or https://.")
            return
        try:
            key, iv = E.parse_key(self.key.get()), E.parse_iv(self.iv.get())
        except (ValueError, OSError) as ex:
            self.error.configure(text=str(ex))
            return
        self.result = (url, {"key": key, "iv": iv, "referer": referer, "name": self.name.get().strip()})
        self._close()

    def _cancel(self):
        self.result = None
        self._close()

    def _close(self):
        self.grab_release()
        self.destroy()

    @classmethod
    def ask(cls, parent, url="", opts=None, editing=False):
        """(url, options) or None."""
        d = cls(parent, url, opts, editing)
        parent.wait_window(d)
        return d.result
