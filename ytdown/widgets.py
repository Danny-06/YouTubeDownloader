"""Reusable widgets: themed popup menus, menu bar, dropdowns, status pills, dialogs, thumbnails."""

import io
import os
import re
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
from collections import OrderedDict

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import theme as T
from .engine import resource_path

ICON = resource_path("icon.ico")


def set_window_icon(win):
    if os.path.isfile(ICON):
        try:
            win.iconbitmap(ICON)
        except tk.TclError:
            pass


class frozen:
    """with frozen(window): the changes inside appear at once, not widget by widget (Windows).

    Tk repaints its widgets one after another, so the screen would show the change spreading. Instead the window
    is covered with a still picture of itself while everything is changed and repainted underneath."""

    def __init__(self, win):
        self.win, self.cover, self.hwnd = win, None, None

    def __enter__(self):
        if sys.platform != "win32" or not self.win.winfo_viewable() or self.win.state() != "normal" and                 self.win.state() != "zoomed":
            return self
        try:
            import ctypes
            from ctypes import wintypes

            from PIL import ImageTk

            user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")  # own copies: argtypes stay here
            self.hwnd = user32.GetParent(self.win.winfo_id()) or self.win.winfo_id()
            w, h = self.win.winfo_width(), self.win.winfo_height()
            if w < 10 or h < 10:
                return self
            user32.GetDC.restype = wintypes.HDC
            gdi32.CreateCompatibleDC.restype = wintypes.HDC
            gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
            for f, args in ((user32.ReleaseDC, [wintypes.HWND, wintypes.HDC]), (gdi32.DeleteDC, [wintypes.HDC]),
                            (gdi32.DeleteObject, [wintypes.HGDIOBJ]), (gdi32.SelectObject, [wintypes.HDC, wintypes.HGDIOBJ]),
                            (user32.PrintWindow, [wintypes.HWND, wintypes.HDC, wintypes.UINT]),
                            (gdi32.GetBitmapBits, [wintypes.HBITMAP, ctypes.c_long, ctypes.c_void_p])):
                f.argtypes = args
            dc = user32.GetDC(self.hwnd)
            mem = gdi32.CreateCompatibleDC(dc)
            bmp = gdi32.CreateCompatibleBitmap(dc, w, h)
            gdi32.SelectObject(mem, bmp)
            ok = user32.PrintWindow(self.hwnd, mem, 3)  # the client area, as it's on screen
            buf = ctypes.create_string_buffer(w * h * 4)
            gdi32.GetBitmapBits(bmp, len(buf), buf)
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(mem)
            user32.ReleaseDC(self.hwnd, dc)
            if not ok:
                return self
            img = Image.frombuffer("RGB", (w, h), buf.raw, "raw", "BGRX", 0, 1)
            cover = self.cover = tk.Toplevel(self.win)  # stored at once: whatever fails below, the except removes it
            cover.overrideredirect(True)
            cover.geometry(f"{w}x{h}+{self.win.winfo_rootx()}+{self.win.winfo_rooty()}")
            self.photo = ImageTk.PhotoImage(img, master=cover)
            tk.Label(cover, image=self.photo, bd=0, highlightthickness=0).pack()
            cover.update()  # on screen before anything changes
        except Exception:
            if self.cover is not None:
                try:
                    self.cover.destroy()
                except Exception:
                    pass
            self.cover = self.photo = None
        return self

    def __exit__(self, *exc):
        try:
            if self.hwnd:  # repaint everything, backgrounds too, before the picture goes
                import ctypes

                ctypes.windll.user32.RedrawWindow(self.hwnd, None, None, 0x0001 | 0x0004 | 0x0080 | 0x0400)
                self.win.update()
                self.win.update()
        except Exception:
            pass
        if self.cover is not None:
            try:
                self.cover.destroy()
            except Exception:
                pass
            self.cover = self.photo = None
        return False


def dark_titlebar(win):
    """Match the window frame to the theme (Windows 10/11), without hiding the window."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
        value = ctypes.c_int(1 if T.is_dark() else 0)
        for attr in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), 4) == 0:
                break
    except Exception:
        pass


def prepare_dialog(win, parent, title):
    """Common setup for our CTkToplevels: icon, title, owner, themed frame — before first show."""
    win.withdraw()
    set_window_icon(win)
    win.title(title)
    win.transient(parent)
    dark_titlebar(win)
    # Tk can give the window a new frame when it comes back (e.g. after the main window was minimized and
    # restored), and a new frame starts light: theme it again whenever it is shown
    win.bind("<Map>", lambda e: win.after_idle(lambda: dark_titlebar(win)) if e.widget is win else None, add="+")
    release_on_destroy(win, own_dialog=True)


def release_on_destroy(win, own_dialog=False):
    """When the window is destroyed: its pending timers (after_for) are cancelled, and CustomTkinter's scaling tracker
    and the popup menus let go of it (they kept every closed dialog alive). own_dialog: a CTkToplevel just made."""
    if getattr(win, "_ytd_release", False):
        return
    win._ytd_release = True
    if own_dialog:
        win._ytd_focus_cmd = _own_focus_binding(win)

    def gone(e):
        if e.widget is not win:
            return
        for job in list(getattr(win, "_ytd_jobs", ())):
            try:
                win.after_cancel(job)
            except (tk.TclError, ValueError):
                pass
        win._ytd_jobs = set()
        _drop_bind_all(win)
        PopupMenu.forget_root(win)
        ctk.ScalingTracker.window_dpi_scaling_dict.pop(win, None)
        ctk.ScalingTracker.window_widgets_dict.pop(win, None)
    win.bind("<Destroy>", gone, add="+")


def _own_focus_binding(win):
    """CTkToplevel adds an application-wide <Button-1> binding (set_focus) for each window and never removes it: the
    command name of the one it just added (called right after the window was made), or None."""
    try:
        blocks = [b for b in str(win.tk.call("bind", "all", "<Button-1>")).splitlines() if "set_focus" in b]
        m = re.search(r'\[(\d+set_focus) %#', blocks[-1]) if blocks else None
        return m.group(1) if m else None
    except tk.TclError:
        return None


def _drop_bind_all(win):
    """The window is gone: its set_focus binding and command go too (one more of each stayed for every dialog)."""
    name = getattr(win, "_ytd_focus_cmd", None)
    if not name:
        return
    try:
        blocks = [b for b in str(win.tk.call("bind", "all", "<Button-1>")).splitlines() if b.strip()]  # one per line
        keep = [b for b in blocks if "[" + name + " " not in b]
        win.tk.call("bind", "all", "<Button-1>", "".join(b + "\n" for b in keep))
        win.tk.call("rename", name, "")
        for w in (win, win._root()):  # tkinter would try to delete it again when its owner is destroyed
            if name in (getattr(w, "_tclCommands", None) or ()):
                w._tclCommands.remove(name)
    except tk.TclError:
        pass


def after_for(win, ms, fn):
    """win.after(ms, fn) that is cancelled when win is destroyed (a Tcl timer outlives its widget, and its command
    name can be given to another callback later)."""
    release_on_destroy(win)
    job = None

    def run():
        win._ytd_jobs.discard(job)
        fn()
    job = win.after(ms, run)
    if not hasattr(win, "_ytd_jobs"):
        win._ytd_jobs = set()
    win._ytd_jobs.add(job)
    return job


def show_dialog(win, focus=None):
    """focus: the widget that gets the keyboard once the dialog is modal (focus_force on the window itself would
    leave it on the window, not on the field the dialog wants typed into)."""
    win.deiconify()
    win.lift()
    after_for(win, 40, lambda: _grab_soon(win, 8, focus))


def _grab_soon(win, tries, focus=None):
    """Modal once the window is on screen: a first draw that is slow must not leave the dialog non-modal."""
    try:
        if not win.winfo_exists():
            return
        if win.winfo_viewable() and _grab(win, focus):
            return
    except tk.TclError:
        return
    if tries > 1:
        after_for(win, 100, lambda: _grab_soon(win, tries - 1, focus))


def _grab(win, focus=None):
    try:
        win.focus_force()
        win.grab_set()
        if focus is not None:
            focus.focus_set()
        return True
    except tk.TclError:
        return False


def win11_popup_style(top, border):
    """Rounded corners + thin themed border on Windows 11. Returns False where unsupported."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        top.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(top.winfo_id()) or top.winfo_id()
        pref = ctypes.c_int(3)  # DWMWCP_ROUNDSMALL
        if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), 4) != 0:
            return False
        r, g, b = (int(border[i:i + 2], 16) for i in (1, 3, 5))
        color = ctypes.c_uint(r | g << 8 | b << 16)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(color), 4)
        return True
    except Exception:
        return False


def chevron_image(size=10):
    """Small down-chevron as a CTkImage (dark stroke for light theme, light stroke for dark)."""
    def draw(color):
        s = size * 4
        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.line([(s * 0.18, s * 0.36), (s * 0.5, s * 0.66), (s * 0.82, s * 0.36)], fill=color, width=int(s * 0.12),
               joint="curve")
        return img

    return ctk.CTkImage(light_image=draw("#686c75"), dark_image=draw("#989aa4"), size=(size, size))


_icon_cache = {}


def icon(name, size=16, color=("#16171b", "#ececf1")):
    """Small drawn icon as a CTkImage (crisp at any scaling: drawn at 4x and scaled down).

    name: play, pause, to_start, to_end, prev, next, mark_in, mark_out, loop, vol0, vol1, vol2, mute
    color: one colour or a (light, dark) pair.
    """
    key = (name, size, color if isinstance(color, str) else tuple(color))
    if key in _icon_cache:
        return _icon_cache[key]
    light, dark = (color, color) if isinstance(color, str) else color
    img = ctk.CTkImage(light_image=draw_icon(name, size * 2, light), dark_image=draw_icon(name, size * 2, dark),
                       size=(size, size))
    _icon_cache[key] = img
    return img


def draw_icon(name, px, col):
    """The icon as a px x px PIL image (for canvases: wrap it in ImageTk.PhotoImage)."""
    size = px

    def draw(col):
        s = size * 4
        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        P = lambda *pts: [(x * s, y * s) for x, y in pts]  # noqa: E731
        stroke = max(2, int(s * 0.11))
        if name == "play":
            d.polygon(P((0.27, 0.15), (0.27, 0.85), (0.85, 0.5)), fill=col)
        elif name == "pause":
            for x0 in (0.24, 0.58):
                d.rounded_rectangle([x0 * s, 0.17 * s, (x0 + 0.18) * s, 0.83 * s], radius=s * 0.04, fill=col)
        elif name in ("to_start", "to_end"):
            bar = [0.16 * s, 0.2 * s, 0.29 * s, 0.8 * s]
            tri = P((0.84, 0.2), (0.84, 0.8), (0.32, 0.5))
            if name == "to_end":
                bar = [s - bar[2], bar[1], s - bar[0], bar[3]]
                tri = [(s - x, y) for x, y in tri]
            d.rounded_rectangle(bar, radius=s * 0.03, fill=col)
            d.polygon(tri, fill=col)
        elif name in ("prev", "next"):
            pts = P((0.62, 0.2), (0.32, 0.5), (0.62, 0.8))
            if name == "next":
                pts = [(s - x, y) for x, y in pts]
            d.line(pts, fill=col, width=stroke, joint="curve")
            for x, y in (pts[0], pts[2]):
                r = stroke / 2
                d.ellipse([x - r, y - r, x + r, y + r], fill=col)
        elif name in ("mark_in", "mark_out"):  # a bracket at the playhead: [> marks the start, <] the end
            w = max(2, int(s * 0.1))
            br = P((0.36, 0.14), (0.16, 0.14), (0.16, 0.86), (0.36, 0.86))
            tri = P((0.44, 0.27), (0.44, 0.73), (0.86, 0.5))
            if name == "mark_out":
                br, tri = [(s - x, y) for x, y in br], [(s - x, y) for x, y in tri]
            d.line(br, fill=col, width=w, joint="curve")
            d.polygon(tri, fill=col)
        elif name == "scissors":
            w = max(2, int(s * 0.08))
            for cx, cy in ((0.27, 0.73), (0.73, 0.73)):  # finger rings
                r = 0.13
                d.ellipse([(cx - r) * s, (cy - r) * s, (cx + r) * s, (cy + r) * s], outline=col, width=w)
            d.line(P((0.35, 0.62), (0.76, 0.12)), fill=col, width=w)  # blades
            d.line(P((0.65, 0.62), (0.24, 0.12)), fill=col, width=w)
            r = s * 0.045
            d.ellipse([0.5 * s - r, 0.43 * s - r, 0.5 * s + r, 0.43 * s + r], fill=col)  # pivot
        elif name == "link":  # two chain links, drawn flat and turned
            w = max(2, int(s * 0.09))
            for x0, x1 in ((0.04, 0.50), (0.50, 0.96)):
                d.rounded_rectangle([x0 * s, 0.34 * s, x1 * s, 0.66 * s], radius=s * 0.16, outline=col, width=w)
            d.rectangle([0.40 * s, 0.30 * s, 0.60 * s, 0.70 * s], fill=(0, 0, 0, 0))  # open the inner ends
            d.line(P((0.32, 0.5), (0.68, 0.5)), fill=col, width=w)
            img = img.rotate(45, resample=Image.BICUBIC)
        elif name == "loop":  # two arrows going round
            w = max(2, int(s * 0.09))
            d.rounded_rectangle([0.12 * s, 0.26 * s, 0.88 * s, 0.74 * s], radius=s * 0.2, outline=col, width=w)
            clear = (0, 0, 0, 0)
            d.rectangle([0.50 * s, 0.18 * s, 0.70 * s, 0.34 * s], fill=clear)  # gaps for the arrow heads
            d.rectangle([0.30 * s, 0.66 * s, 0.50 * s, 0.82 * s], fill=clear)
            d.polygon(P((0.48, 0.12), (0.48, 0.40), (0.68, 0.26)), fill=col)  # top: to the right
            d.polygon(P((0.52, 0.60), (0.52, 0.88), (0.32, 0.74)), fill=col)  # bottom: to the left
        elif name == "list":  # a chapter list: dots with lines
            w = max(2, int(s * 0.1))
            for y in (0.24, 0.5, 0.76):
                r = 0.075
                d.ellipse([(0.16 - r) * s, (y - r) * s, (0.16 + r) * s, (y + r) * s], fill=col)
                d.line(P((0.34, y), (0.88, y)), fill=col, width=w)
        elif name == "subtitles":  # a screen with two lines of text at the bottom
            w = max(2, int(s * 0.085))
            d.rounded_rectangle([0.06 * s, 0.18 * s, 0.94 * s, 0.82 * s], radius=s * 0.12, outline=col, width=w)
            lw = max(2, int(s * 0.09))
            d.line(P((0.22, 0.56), (0.52, 0.56)), fill=col, width=lw)
            d.line(P((0.60, 0.56), (0.78, 0.56)), fill=col, width=lw)
            d.line(P((0.22, 0.69), (0.40, 0.69)), fill=col, width=lw)
            d.line(P((0.48, 0.69), (0.78, 0.69)), fill=col, width=lw)
        elif name == "check":
            d.line(P((0.16, 0.54), (0.40, 0.78), (0.84, 0.26)), fill=col, width=max(2, int(s * 0.12)), joint="curve")
        elif name == "download":  # an arrow down onto a tray
            w = max(2, int(s * 0.1))
            d.line(P((0.5, 0.08), (0.5, 0.58)), fill=col, width=w)
            d.polygon(P((0.26, 0.42), (0.74, 0.42), (0.5, 0.70)), fill=col)
            d.line(P((0.12, 0.66), (0.12, 0.88), (0.88, 0.88), (0.88, 0.66)), fill=col, width=w, joint="curve")
        elif name == "film":
            d.rounded_rectangle([0.04 * s, 0.14 * s, 0.96 * s, 0.86 * s], radius=s * 0.1, fill=col)
            for x in (0.10, 0.78):
                for y in (0.22, 0.43, 0.64):  # the holes along the sides
                    d.rectangle([x * s, y * s, (x + 0.12) * s, (y + 0.13) * s], fill=(0, 0, 0, 0))
        elif name == "picture":
            w = max(2, int(s * 0.085))
            d.rounded_rectangle([0.07 * s, 0.14 * s, 0.93 * s, 0.86 * s], radius=s * 0.1, outline=col, width=w)
            d.ellipse([0.22 * s, 0.27 * s, 0.38 * s, 0.43 * s], fill=col)  # sun
            d.polygon(P((0.13, 0.80), (0.36, 0.53), (0.49, 0.66), (0.66, 0.42), (0.87, 0.72), (0.87, 0.80)), fill=col)
        elif name == "note":
            w = max(2, int(s * 0.09))
            for cx, cy in ((0.24, 0.80), (0.74, 0.72)):
                d.ellipse([(cx - 0.15) * s, (cy - 0.12) * s, (cx + 0.15) * s, (cy + 0.12) * s], fill=col)
            d.line(P((0.35, 0.80), (0.35, 0.18)), fill=col, width=w)
            d.line(P((0.85, 0.72), (0.85, 0.10)), fill=col, width=w)
            d.polygon(P((0.31, 0.16), (0.89, 0.06), (0.89, 0.25), (0.31, 0.35)), fill=col)
        elif name == "folder":
            w = max(2, int(s * 0.085))
            d.line(P((0.09, 0.80), (0.09, 0.20), (0.39, 0.20), (0.48, 0.32), (0.91, 0.32), (0.91, 0.80), (0.09, 0.80),
                     (0.09, 0.70)), fill=col, width=w, joint="curve")
            d.line(P((0.09, 0.45), (0.91, 0.45)), fill=col, width=w)
        elif name == "trash":
            w = max(2, int(s * 0.085))
            d.line(P((0.14, 0.25), (0.86, 0.25)), fill=col, width=w)  # lid
            d.line(P((0.38, 0.25), (0.40, 0.12), (0.60, 0.12), (0.62, 0.25)), fill=col, width=w, joint="curve")
            d.line(P((0.24, 0.31), (0.29, 0.86), (0.71, 0.86), (0.76, 0.31)), fill=col, width=w, joint="curve")
            for x in (0.42, 0.58):  # slots
                d.line(P((x, 0.42), (x, 0.74)), fill=col, width=max(2, int(s * 0.065)))
        elif name.startswith("vol") or name == "mute":
            d.rounded_rectangle([0.08 * s, 0.36 * s, 0.28 * s, 0.64 * s], radius=s * 0.03, fill=col)
            d.polygon(P((0.24, 0.36), (0.5, 0.14), (0.5, 0.86), (0.24, 0.64)), fill=col)
            w = max(2, int(s * 0.08))
            if name == "mute":
                d.line(P((0.62, 0.34), (0.9, 0.66)), fill=col, width=w)
                d.line(P((0.62, 0.66), (0.9, 0.34)), fill=col, width=w)
            else:
                for i, r in enumerate((0.17, 0.33)):
                    if i < int(name[3]):
                        box = [(0.5 - r) * s, (0.5 - r) * s, (0.5 + r) * s, (0.5 + r) * s]
                        d.arc(box, -48, 48, fill=col, width=w)
        return img.resize((size, size), Image.LANCZOS)

    return draw(col)


def site_badge(site, px, bird=False):
    """Where a video comes from, as a small px x px tile in the site's colours ('youtube', 'x', 'instagram');
    None for other sites. Drawn simply (not the sites' logos), readable on any thumbnail. bird: X posts get
    Twitter's blue bird instead of the X."""
    if site not in ("youtube", "x", "instagram"):
        return _letter_badge(site, px)
    if site == "x" and bird:
        return _bird_badge(px)
    s = px * 4
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.26), fill=255)
    if site == "instagram":  # orange at the bottom left to purple at the top right
        stops = [(0.0, (254, 196, 74)), (0.35, (247, 84, 61)), (0.65, (214, 41, 118)), (1.0, (120, 60, 214))]

        def at(t):
            for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
                if t <= t1:
                    f = (t - t0) / (t1 - t0)
                    return tuple(int(a + (b - a) * f) for a, b in zip(c0, c1))
            return stops[-1][1]
        n = 64
        small = Image.new("RGB", (n, n))
        small.putdata([at((x + (n - 1 - y)) / (2 * (n - 1))) for y in range(n) for x in range(n)])
        bg = small.resize((s, s), Image.BILINEAR).convert("RGBA")
    else:
        bg = Image.new("RGBA", (s, s), (255, 0, 51, 255) if site == "youtube" else (15, 15, 15, 255))
    tile = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    tile.paste(bg, (0, 0), mask)
    d = ImageDraw.Draw(tile)
    white = (255, 255, 255, 255)
    P = lambda *pts: [(x * s, y * s) for x, y in pts]  # noqa: E731
    if site == "youtube":  # a play button
        d.polygon(P((0.38, 0.28), (0.38, 0.72), (0.75, 0.5)), fill=white)
    elif site == "x":  # an X: one thick and one thin stroke
        d.polygon(P((0.22, 0.22), (0.38, 0.22), (0.78, 0.78), (0.62, 0.78)), fill=white)
        d.line(P((0.74, 0.22), (0.26, 0.78)), fill=white, width=max(2, int(s * 0.07)))
    else:  # a camera: rounded square, lens, flash
        w = max(2, int(s * 0.075))
        d.rounded_rectangle([0.2 * s, 0.2 * s, 0.8 * s, 0.8 * s], radius=s * 0.17, outline=white, width=w)
        r = 0.135
        d.ellipse([(0.5 - r) * s, (0.5 - r) * s, (0.5 + r) * s, (0.5 + r) * s], outline=white, width=w)
        r = 0.04
        d.ellipse([(0.66 - r) * s, (0.34 - r) * s, (0.66 + r) * s, (0.34 + r) * s], fill=white)
    return tile.resize((px, px), Image.LANCZOS)


def _badge_fonts(text):
    """Windows' fonts that have these letters, best first: Segoe UI Bold, Segoe UI Symbol for ♪ / ♫, Yu Gothic
    (or MS Gothic) for Japanese."""
    fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    if any(ord(c) > 0x3000 for c in text):
        names = ("YuGothB.ttc", "meiryob.ttc", "msgothic.ttc")
    elif any(ord(c) > 0x2000 for c in text):
        names = ("seguisym.ttf", "segoeuib.ttf")
    else:
        names = ("segoeuib.ttf", "arialbd.ttf")
    return [os.path.join(fonts, n) for n in names] + ["DejaVuSans-Bold.ttf"]


def _letter_badge(site, px):
    """The other listed sites (sites.py): a tile in the site's colour with its short mark (SC, ph, ♫…), drawn in the
    UI font. None for sites not listed."""
    from . import sites
    info = sites.get(site)
    if info is None or not info.mark:
        return None
    s = px * 4
    tile = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.26), fill=info.color + (255,))
    light = sum(info.color) > 560  # (white letters on a light tile would not show)
    ink = (20, 20, 20, 255) if light else (255, 255, 255, 255)
    text = info.mark
    size = int(s * (0.62 if len(text) == 1 else 0.46 if len(text) == 2 else 0.36))
    fnt = None
    for path in _badge_fonts(text):
        try:
            fnt = ImageFont.truetype(path, size)
            break
        except Exception:
            continue
    if fnt is None:
        fnt = ImageFont.load_default()
    box = d.textbbox((0, 0), text, font=fnt)
    w, h = box[2] - box[0], box[3] - box[1]
    d.text(((s - w) / 2 - box[0], (s - h) / 2 - box[1]), text, font=fnt, fill=ink)
    return tile.resize((px, px), Image.LANCZOS)


# Twitter's bird: the "twitter" icon of Font Awesome Free 5 (CC BY 4.0, fontawesome.com), in a 512 x 512 box
_BIRD = ("M459.37 151.716c.325 4.548.325 9.097.325 13.645 0 138.72-105.583 298.558-298.558 298.558-59.452 0-114.68"
         "-17.219-161.137-47.106 8.447.974 16.568 1.299 25.34 1.299 49.055 0 94.213-16.568 130.274-44.832-46.132-.975"
         "-84.792-31.188-98.112-72.772 6.498.974 12.995 1.624 19.818 1.624 9.421 0 18.843-1.3 27.614-3.573-48.081"
         "-9.747-84.143-51.98-84.143-102.985v-1.299c13.969 7.797 30.214 12.67 47.431 13.319-28.264-18.843-46.781"
         "-51.005-46.781-87.391 0-19.492 5.197-37.36 14.294-52.954 51.655 63.675 129.3 105.258 216.365 109.807-1.624"
         "-7.797-2.599-15.918-2.599-24.04 0-57.828 46.782-104.934 104.934-104.934 30.213 0 57.502 12.67 76.67 33.137"
         " 23.715-4.548 46.456-13.32 66.599-25.34-7.798 24.366-24.366 44.833-46.132 57.827 21.117-2.273 41.584-8.122"
         " 60.426-16.243-14.292 20.791-32.161 39.308-52.628 54.253z")


def _path_points(d, steps=12):
    """The outline of an SVG path (M, L, H, V, C and Z, absolute or relative) as points; curves as short lines."""
    import re

    toks = re.findall(r"[A-Za-z]|-?(?:\d+\.?\d*|\.\d+)", d)
    pts, i, cmd, x, y = [], 0, "M", 0.0, 0.0

    def num():
        nonlocal i
        i += 1
        return float(toks[i - 1])

    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
            if cmd in "zZ":
                continue
        rel, c = cmd.islower(), cmd.lower()
        if c in "ml":
            nx, ny = num(), num()
            x, y = (x + nx, y + ny) if rel else (nx, ny)
            pts.append((x, y))
        elif c == "h":
            v = num()
            x = x + v if rel else v
            pts.append((x, y))
        elif c == "v":
            v = num()
            y = y + v if rel else v
            pts.append((x, y))
        elif c == "c":
            a = [num() for _ in range(6)]
            if rel:
                a = [v + (x if k % 2 == 0 else y) for k, v in enumerate(a)]
            for t in (j / steps for j in range(1, steps + 1)):
                m = 1 - t
                pts.append((m ** 3 * x + 3 * m * m * t * a[0] + 3 * m * t * t * a[2] + t ** 3 * a[4],
                            m ** 3 * y + 3 * m * m * t * a[1] + 3 * m * t * t * a[3] + t ** 3 * a[5]))
            x, y = a[4], a[5]
        else:
            raise ValueError(f"path command {cmd} isn't supported")
    return pts


def _bird_badge(px):
    """Twitter's white bird on its blue."""
    s = px * 4
    tile = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.26), fill=(29, 155, 240, 255))
    pad, size = 0.17 * s, 0.66 * s
    d.polygon([(pad + x / 512 * size, pad + y / 512 * size + 0.01 * s) for x, y in _path_points(_BIRD)],
              fill=(255, 255, 255, 255))
    return tile.resize((px, px), Image.LANCZOS)


def arrows_leave_selection(root):
    """In text boxes, Left / Right with text selected go to the start / end of the selection, as in other Windows
    apps. Tk on its own moves one character from wherever the cursor is."""
    for event, edge in (("<<PrevChar>>", "sel.first"), ("<<NextChar>>", "sel.last")):
        usual = root.tk.call("bind", "Entry", event)
        root.tk.call("bind", "Entry", event, f"if {{[%W selection present]}} "
                                             f"{{tk::EntrySetCursor %W [%W index {edge}]}} else {{{usual}}}")


def place_cursor(entry, x):
    """Focus a tk.Entry with its cursor where a click at x (in its own coordinates, also outside of it) points."""
    i = 0 if x <= 0 else entry.index("end") if x >= entry.winfo_width() else entry.index(f"@{int(x)}")
    entry.focus_set()
    entry.select_from(i)  # where a Shift+click selects from
    entry.selection_clear()
    entry.icursor(i)
    entry.tk.call("tk::EntrySeeInsert", entry._w)


def click_anywhere(e):
    """A CTkEntry's rounded border is a separate canvas that ignores clicks: make it part of the text box."""
    def click(event):
        if e._entry.cget("state") != "normal":
            return None
        PopupMenu.close_current()
        place_cursor(e._entry, event.x - e._entry.winfo_x())
        return "break"  # else customtkinter gives the focus to the canvas

    e._canvas.bind("<Button-1>", click)
    e._canvas.configure(cursor="xterm")


def app_in_front():
    """True while the window in front belongs to this app."""
    if sys.platform != "win32":
        return True
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value == os.getpid()


# ---- popup menu ----------------------------------------------------------------
class PopupMenu:
    """A themed drop-down list drawn with plain tk (so it can match light/dark exactly).

    entries: dicts with label, command, accel, checked (bool / BooleanVar), enabled (bool / callable);
    None is a separator. Only one popup is open at a time.
    """

    current = None
    _roots = set()
    _click_bound = False

    def __init__(self, root, entries, x, y, owner=None, min_width=0, flip_y=None, on_close=None, on_side=None,
                 initial=-1, font_size=10):
        PopupMenu.close_current()
        self.root, self.owner, self.on_close, self.on_side = root, owner, on_close, on_side
        self._jobs = set()
        self.view = None
        self._install(root)
        c = self.colors()
        self.c = c
        top = self.top = tk.Toplevel(root)
        top.withdraw()
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.configure(bg=c["border"])
        rounded = win11_popup_style(top, c["border"])
        body = self.body = tk.Frame(top, bg=c["bg"], padx=5, pady=5, highlightthickness=0, takefocus=1)
        body.pack(padx=0 if rounded else 1, pady=0 if rounded else 1, fill="both", expand=True)
        fnt = (T.FAMILY, font_size)

        self.rows = []
        for e in entries:
            if e is None:
                tk.Frame(body, bg=c["sep"], height=1).pack(fill="x", padx=8, pady=4)
                continue
            enabled = e.get("enabled", True)
            enabled = enabled() if callable(enabled) else bool(enabled)
            checked = e.get("checked", False)
            checked = checked.get() if hasattr(checked, "get") else bool(checked)
            row = tk.Frame(body, bg=c["bg"])
            row.pack(fill="x")
            row.columnconfigure(1, weight=1)
            mark = tk.Label(row, text="✓" if checked else "", width=2, bg=c["bg"], fg=c["check"],
                            font=(T.FAMILY, font_size, "bold"))
            text = tk.Label(row, text=e["label"], anchor="w", bg=c["bg"], font=fnt, pady=5,
                            fg=c["fg"] if enabled else c["disabled"])
            accel = tk.Label(row, text=e.get("accel", ""), anchor="e", bg=c["bg"], font=fnt,
                             fg=c["muted"] if enabled else c["disabled"])
            mark.grid(row=0, column=0, padx=(4, 2))
            text.grid(row=0, column=1, sticky="w")
            accel.grid(row=0, column=2, sticky="e", padx=(28 if e.get("accel") else 0, 12))
            k = len(self.rows)
            self.rows.append((row, (mark, text, accel), e, enabled))
            for w in (row, mark, text, accel):
                w.bind("<Enter>", lambda ev, k=k: self.set_active(k))
                w.bind("<ButtonRelease-1>", lambda ev, k=k: self.activate(k))
        if min_width:
            tk.Frame(body, bg=c["bg"], width=max(0, min_width - 12), height=0).pack()

        top.update_idletasks()
        w, h = top.winfo_reqwidth(), top.winfo_reqheight()
        # the screen the click is on (winfo_screenwidth is only the main one), without the taskbar
        left, top_edge, right, bottom = work_area(root, (x, y))
        if y + h > bottom - 8 and flip_y is not None and flip_y - h > top_edge + 8:
            y = flip_y - h
        room = bottom - top_edge - 16
        if h > room:  # taller than the screen: scroll instead of running off it
            h = self._scrolling(room, h)
        y = max(top_edge + 8, min(y, bottom - h - 8))
        x = max(left, min(x, right - w - 4))
        top.geometry(f"+{x}+{y}")
        top.deiconify()
        top.lift()
        try:
            self.prev_focus = root.focus_get()
        except (KeyError, tk.TclError):
            self.prev_focus = None
        self.active = -1
        for key, fn in (("<Up>", lambda: self.move(-1)), ("<Down>", lambda: self.move(1)),
                        ("<Return>", lambda: self.activate(self.active)), ("<space>", lambda: self.activate(self.active)),
                        ("<Escape>", self.close), ("<Left>", lambda: self.side(-1)), ("<Right>", lambda: self.side(1))):
            body.bind(key, lambda ev, fn=fn: (fn(), "break")[1])
        body.focus_force()
        PopupMenu.current = self
        # the menu itself has the keyboard focus, so it notices when that goes elsewhere
        body.bind("<FocusOut>", lambda ev: self._after(60, self._check_own_focus))
        self._was_in_front = False
        self._after(150, self._watch)
        if initial >= 0:
            self.set_active(initial)

    def _after(self, ms, fn):
        """A timer of the menu's window; close() cancels what is still waiting."""
        job = None

        def run():
            self._jobs.discard(job)
            fn()
        job = self.top.after(ms, run)
        self._jobs.add(job)

    def _scrolling(self, room, h):
        """The menu is taller than `room`: show `room` of it, the wheel and the arrow keys move the rest into view.
        Returns the new height of the window."""
        top, body = self.top, self.body
        outer = h - body.winfo_reqheight()
        body_h, body_w = body.winfo_reqheight(), body.winfo_reqwidth()
        body.pack_forget()
        view = self.view = tk.Canvas(top, bg=self.c["bg"], highlightthickness=0, bd=0, width=body_w,
                                     height=room - outer - 2)
        self._body_h = body_h
        view.pack(padx=1, pady=1)
        view.create_window(0, 0, window=body, anchor="nw")
        body.lift(view)
        view.configure(scrollregion=(0, 0, body_w, body_h))
        top.bind("<MouseWheel>", lambda ev: view.yview_scroll(-1 if ev.delta > 0 else 1, "units") or "break")
        view.configure(yscrollincrement=max(1, body_h // max(1, len(self.rows))))
        top.update_idletasks()
        return top.winfo_reqheight()

    def _show_row(self, k):
        view = getattr(self, "view", None)
        if view is None:
            return
        row = self.rows[k][0]
        y0, y1 = row.winfo_y(), row.winfo_y() + row.winfo_height()
        top, bottom = view.canvasy(0), view.canvasy(view.winfo_height())
        total = max(1, self._body_h)
        if y0 < top:
            view.yview_moveto(y0 / total)
        elif y1 > bottom:
            view.yview_moveto((y1 - view.winfo_height()) / total)

    @staticmethod
    def colors():
        return {
            "bg": T.pick(T.SURFACE), "border": T.pick(T.BORDER_STRONG), "hover": T.pick(T.ACCENT_BG),
            "fg": T.pick(T.TEXT), "muted": T.pick(T.MUTED), "disabled": T.pick(T.FAINT),
            "sep": T.pick(T.BORDER), "check": T.pick(T.ACCENT_TEXT),
        }

    @classmethod
    def _install(cls, root):
        if root in cls._roots:
            return
        cls._roots.add(root)
        if not cls._click_bound:  # bind_all is for the whole application: once, not once per window
            cls._click_bound = True  # through the main window: it outlives the dialogs (a destroyed widget takes its commands along)
            (getattr(tk, "_default_root", None) or root).bind_all("<Button-1>", cls._global_click, add="+")
        root.bind("<Configure>", lambda e: e.widget is root and cls.close_current(), add="+")
        root.bind("<FocusOut>", lambda e: after_for(root, 80, cls._check_focus), add="+")
        release_on_destroy(root)

    @classmethod
    def forget_root(cls, root):
        cls._roots.discard(root)
        if cls.current is not None and cls.current.root is root:
            cls.close_current()

    @classmethod
    def close_current(cls):
        if cls.current is not None:
            cls.current.close()

    @classmethod
    def _global_click(cls, event):
        p = cls.current
        if p is None:
            return
        w = str(event.widget)
        for mine in (p.top, p.owner):  # the window itself or inside it: ".!toplevel2" is not inside ".!toplevel"
            if mine is not None and (w == str(mine) or w.startswith(str(mine) + ".")):
                return
        p.close()

    @classmethod
    def _check_focus(cls):
        p = cls.current
        if p is None:
            return
        try:
            focused = p.root.focus_get()
        except (KeyError, tk.TclError):
            focused = None
        if focused is None:
            p.close()

    def _check_own_focus(self):
        if PopupMenu.current is not self:
            return
        try:
            focused = self.root.focus_get()
        except (KeyError, tk.TclError):
            focused = None
        if focused is None or not (str(focused) == str(self.top) or str(focused).startswith(str(self.top) + ".")):
            self.close()

    def _watch(self):
        """Another app came to the front (Alt+Tab, a click elsewhere, minimized): close."""
        if PopupMenu.current is not self:
            return
        front = app_in_front()
        if self._was_in_front and not front:
            self.close()
            return
        self._was_in_front = self._was_in_front or front
        self._after(150, self._watch)

    def set_active(self, k):
        self.active = k
        if 0 <= k < len(self.rows):
            self._show_row(k)
        for j, (row, labels, _e, enabled) in enumerate(self.rows):
            bg = self.c["hover"] if j == k and enabled else self.c["bg"]
            row.configure(bg=bg)
            for w in labels:
                w.configure(bg=bg)

    def move(self, step):
        k = self.active
        for _ in range(len(self.rows)):
            k = (k + step) % len(self.rows)
            if self.rows[k][3]:
                self.set_active(k)
                return

    def side(self, step):
        if self.on_side:
            self.on_side(step)

    def activate(self, k):
        if not (0 <= k < len(self.rows)):
            return
        _row, _labels, e, enabled = self.rows[k]
        if not enabled:
            return
        self.close()
        checked = e.get("checked")
        if hasattr(checked, "set"):
            checked.set(not checked.get())
        if e.get("command"):
            self.root.after(1, e["command"])

    def close(self):
        if PopupMenu.current is self:
            PopupMenu.current = None
        for job in list(self._jobs):
            try:
                self.top.after_cancel(job)
            except (tk.TclError, ValueError):
                pass
        self._jobs.clear()
        try:
            self.top.destroy()
        except tk.TclError:
            pass
        if self.prev_focus is not None:
            try:
                self.prev_focus.focus_set()
            except tk.TclError:
                pass
        if self.on_close:
            self.on_close()


# ---- menu bar -------------------------------------------------------------------
class MenuBar:
    """File / View / Help bar whose drop-downs are PopupMenus (follow the theme, keyboard friendly)."""

    def __init__(self, root):
        self.root = root
        self.frame = tk.Frame(root, bd=0, highlightthickness=0)
        self.frame.pack(side="top", fill="x")
        self.titles = []
        self.open_index = None

    def add(self, title, entries):
        i = len(self.titles)
        lbl = tk.Label(self.frame, text=title, padx=10, pady=4, bd=0, font=(T.FAMILY, 10), underline=0)
        lbl.pack(side="left", padx=(6 if i == 0 else 0, 0), pady=2)
        lbl.bind("<Button-1>", lambda e: self.toggle(i))
        lbl.bind("<Enter>", lambda e: self._hover(i, True))
        lbl.bind("<Leave>", lambda e: self._hover(i, False))
        self.root.bind(f"<Alt-{title[0].lower()}>", lambda e: (self.open(i, keyboard=True), "break")[1])
        self.titles.append((lbl, entries))
        self.repaint()

    def repaint(self, hover=None):
        bar, on, fg = T.pick(T.BG), T.pick(T.FIELD_HOVER), T.pick(T.TEXT)
        self.frame.configure(bg=bar)
        for i, (lbl, _) in enumerate(self.titles):
            lbl.configure(bg=on if i in (self.open_index, hover) else bar, fg=fg)

    def toggle(self, i):
        if self.open_index == i and PopupMenu.current is not None:
            PopupMenu.close_current()
        else:
            self.open(i)

    def _hover(self, i, inside):
        if inside and PopupMenu.current is not None and self.open_index is not None and self.open_index != i:
            self.open(i)
        else:
            self.repaint(hover=i if inside else None)

    def open(self, i, keyboard=False):
        lbl, entries = self.titles[i]
        self.open_index = i
        PopupMenu(self.root, entries, lbl.winfo_rootx(), lbl.winfo_rooty() + lbl.winfo_height() + 2, owner=lbl,
                  on_close=self._closed, on_side=lambda step: self.open((i + step) % len(self.titles), True),
                  initial=-1)
        self.open_index = i  # close of the previous popup reset it
        self.repaint()
        if keyboard and PopupMenu.current:
            PopupMenu.current.move(1)

    def _closed(self):
        self.open_index = None
        self.repaint()


# ---- dropdown --------------------------------------------------------------------
class Dropdown(ctk.CTkFrame):
    """Compact select box: shows the current choice, opens a themed PopupMenu.

    values: list of strings or (value, label) pairs.
    """

    _chevron = None

    def __init__(self, master, values, value=None, command=None, width=130, height=30, prefix=""):
        super().__init__(master, width=width, height=height, corner_radius=8, fg_color=T.FIELD)
        self.grid_propagate(False)
        self.pack_propagate(False)
        if Dropdown._chevron is None:
            Dropdown._chevron = chevron_image()
        self.command, self.prefix, self.state = command, prefix, "normal"
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.label = ctk.CTkLabel(self, text="", anchor="w", font=T.font(13), text_color=T.TEXT, height=height - 4)
        self.label.grid(row=0, column=0, sticky="ew", padx=(10, 2))
        self.chev = ctk.CTkLabel(self, text="", image=Dropdown._chevron, width=16, height=height - 4)
        self.chev.grid(row=0, column=1, padx=(0, 8))
        for w in (self, self.label, self.chev):
            w.bind("<Button-1>", self._click)
            w.bind("<Enter>", lambda e: self._hover(True))
            w.bind("<Leave>", lambda e: self._hover(False))
        self.set_values(values, value)

    def set_values(self, values, value=None):
        self.values = [v if isinstance(v, tuple) else (v, v) for v in values]
        keys = [v for v, _ in self.values]
        self.value = value if value in keys else (keys[0] if keys else None)
        self._show()

    def get(self):
        return self.value

    def set(self, value):
        self.value = value
        self._show()

    def set_state(self, state):
        self.state = state
        self.label.configure(text_color=T.TEXT if state == "normal" else T.FAINT)
        self.configure(fg_color=T.FIELD)

    def _show(self):
        label = f"{self.prefix}{next((lbl for v, lbl in self.values if v == self.value), '')}"
        room = max(4, int((self._desired_width - 36) / 6.6))  # rough characters that fit at 12 px
        if len(label) > room:
            label = label[: room - 1].rstrip() + "…"
        self.label.configure(text=label)

    def _hover(self, inside):
        if self.state == "normal":
            self.configure(fg_color=T.FIELD_HOVER if inside else T.FIELD)

    def _click(self, event=None):
        if self.state != "normal":
            return
        if PopupMenu.current is not None and PopupMenu.current.owner is self:
            PopupMenu.close_current()
            return
        entries = [{"label": lbl, "checked": v == self.value, "command": lambda v=v: self._choose(v)}
                   for v, lbl in self.values]
        current = next((i for i, (v, _) in enumerate(self.values) if v == self.value), -1)
        top = self.winfo_rooty()
        PopupMenu(self.winfo_toplevel(), entries, self.winfo_rootx(), top + self.winfo_height() + 4, owner=self,
                  min_width=self.winfo_width(), flip_y=top - 4, initial=current)

    def _choose(self, v):
        changed = v != self.value
        self.set(v)
        if changed and self.command:
            self.command(v)


# ---- small pieces --------------------------------------------------------------------
class Pill(ctk.CTkLabel):
    def __init__(self, master, status="ready", text=None):
        super().__init__(master, text="", height=24, corner_radius=12, font=T.font(12, "bold"))
        self.set(status, text)

    def set(self, status, text=None):
        label, fg, bg = T.STATUS[status]
        self.configure(text=f"  {text or label}  ", text_color=fg, fg_color=bg)


def button(master, text, command=None, kind="secondary", width=None, height=34, **kw):
    styles = {
        "primary": dict(fg_color=T.ACCENT, hover_color=T.ACCENT_HOVER, text_color="#ffffff"),
        "secondary": dict(fg_color=T.FIELD, hover_color=T.FIELD_HOVER, text_color=T.TEXT),
        "ghost": dict(fg_color="transparent", hover_color=T.FIELD, text_color=T.MUTED),
        "danger": dict(fg_color="transparent", hover_color=T.ERROR_BG, text_color=T.ERROR),
    }
    args = dict(styles[kind], text=text, command=command, height=height, corner_radius=8,
                font=T.font(14 if height >= 34 else 13, "bold" if kind == "primary" else "normal"))
    if width:
        args["width"] = width
    args.update(kw)
    return ctk.CTkButton(master, **args)


def _monitor_dpi_scaling(at):
    """The display scaling (1.0 = 100%) of the screen at the point `at` (real pixels)."""
    if sys.platform != "win32":
        return 1.0
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32")
    user32.MonitorFromPoint.restype = wintypes.HMONITOR
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    x, y = wintypes.UINT(), wintypes.UINT()
    try:
        if ctypes.windll.shcore.GetDpiForMonitor(user32.MonitorFromPoint(wintypes.POINT(*at), 2), 0,
                                                ctypes.byref(x), ctypes.byref(y)) == 0:
            return (x.value + y.value) / (2 * 96)
    except (AttributeError, OSError):
        pass
    return 1.0


def match_screen_scaling(win, at):
    """Before a hidden dialog is shown at `at`: its CustomTkinter scaling becomes that screen's. A new window starts
    with the scaling of the screen Windows first puts it on (the main one), so a dialog for a window on another
    screen was sized for the wrong scaling, then redrawn once shown."""
    try:
        tracker = ctk.ScalingTracker
        scaling = _monitor_dpi_scaling(at)
        if win in tracker.window_dpi_scaling_dict and tracker.window_dpi_scaling_dict[win] != scaling:
            tracker.window_dpi_scaling_dict[win] = scaling
            win.block_update_dimensions_event()
            tracker.update_scaling_callbacks_for_window(win)
            win.unblock_update_dimensions_event()
            # CustomTkinter then holds the window at its old size (200x200 for a new dialog) for 1 s against
            # Windows snapping it back mid-drag; a hidden dialog isn't being dragged: let go now, or the close
            # warning showed squeezed on the monitor for a second (user 2026-12-08)
            win._set_scaled_min_max()
    except (AttributeError, KeyError, tk.TclError):
        pass


def window_centre(win):
    """The middle of a shown window, in real pixels."""
    win.update_idletasks()
    return win.winfo_rootx() + win.winfo_width() // 2, win.winfo_rooty() + win.winfo_height() // 2


def work_area(win, at=None):
    """(left, top, right, bottom) of the screen win is on, without the taskbar; `at`: of the screen at that point
    instead (a dialog that is still hidden is "on" the main screen, wherever it will be shown)."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Info(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("screen", wintypes.RECT), ("work", wintypes.RECT),
                        ("flags", wintypes.DWORD)]
        info = Info(size=ctypes.sizeof(Info))
        user32 = ctypes.WinDLL("user32")
        user32.MonitorFromWindow.restype = wintypes.HMONITOR
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
        user32.MonitorFromPoint.restype = wintypes.HMONITOR
        user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        monitor = user32.MonitorFromPoint(wintypes.POINT(*at), 2) if at else user32.MonitorFromWindow(win.winfo_id(), 2)
        if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return info.work.left, info.work.top, info.work.right, info.work.bottom
    return 0, 0, win.winfo_screenwidth(), win.winfo_screenheight()


def _frame_sizes(win):
    """(side border, title bar height) in real pixels."""
    if sys.platform != "win32":
        return 0, 0
    import ctypes

    metric = ctypes.WinDLL("user32").GetSystemMetrics
    return metric(32) + metric(92), metric(4) + metric(33) + metric(92)  # the side frame is invisible


SCREEN_SHARE = 0.9  # a window opens at most this much of the screen, so it never fills or overflows it


def fit_screen(win, w, h, at=None):
    """w, h shrunk to fit well inside the screen (without the taskbar); the window's minimum size follows.
    `at`: the screen at that point (where a hidden dialog will be shown)."""
    scale = win._get_window_scaling()
    border, title = _frame_sizes(win)
    left, top, right, bottom = work_area(win, at)
    w = min(w, int((right - left - 2 * border) * SCREEN_SHARE / scale))
    h = min(h, int((bottom - top - title) * SCREEN_SHARE / scale))
    mw, mh = getattr(win, "_min_width", 0) or 0, getattr(win, "_min_height", 0) or 0
    if mw > w or mh > h:
        win.minsize(min(mw, w), min(mh, h))
    return w, h


def _place(win, w, h, cx, cy):
    """Size w x h (scaled), its middle near (cx, cy) in real pixels, but all of it on the screen."""
    w, h = fit_screen(win, w, h, (cx, cy))
    scale = win._get_window_scaling()
    border, title = _frame_sizes(win)
    left, top, right, bottom = work_area(win, (cx, cy))
    sw, sh = round(w * scale), round(h * scale)  # the position is in real pixels, the size in scaled ones
    x = min(max(cx - sw // 2, left), right - sw) - border
    y = min(max(cy - (sh + title) // 2, top), bottom - sh - title)
    win.geometry(f"{w}x{h}+{x}+{max(top, y)}")


def req_height(win):
    """The height win asks for, in the scaled units center_on() and geometry() take (Tk gives real pixels)."""
    win.update_idletasks()
    return int(win.winfo_reqheight() / win._get_window_scaling() + 0.999)


def center_on(win, parent, w, h):
    """Over the middle of parent, a little above centre: on parent's screen, at its scaling (user 2026-12-08: the
    close warning showed on the main screen while the app was on the other one)."""
    parent.update_idletasks()
    px, py = parent.winfo_rootx(), parent.winfo_rooty()
    pw, ph = parent.winfo_width(), parent.winfo_height()
    centre = (px + pw // 2, py + ph // 2)
    match_screen_scaling(win, centre)
    sh = round(min(h, fit_screen(win, w, h, centre)[1]) * win._get_window_scaling())
    _place(win, w, h, px + pw // 2, py + max(sh // 2, ph // 3 + sh // 6))


def center_screen(win, w, h):
    """In the middle of the screen (without the taskbar). Works before the window is shown."""
    left, top, right, bottom = work_area(win)
    _place(win, w, h, (left + right) // 2, (top + bottom) // 2)


def keep_on_screen(win, w, h, every=2000):
    """Bring the window back to the middle of the screen (w x h) whenever it is shown but on no screen at all:
    Windows sometimes restores a minimized window as maximized yet leaves it where minimized windows are kept
    (-32000, -32000), and a window can be left on a monitor that was unplugged."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.MonitorFromRect.restype = wintypes.HMONITOR
    user32.MonitorFromRect.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD]

    def check():
        try:
            if not win.winfo_exists():
                return
            hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
            if user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
                r = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(r))
                if not user32.MonitorFromRect(ctypes.byref(r), 0):  # MONITOR_DEFAULTTONULL: on no monitor
                    # SW_SHOWNORMAL: out of the broken maximized state. From another thread: called on this one,
                    # Windows runs Tk's (Python) event handlers inside the call, which crashes Python.
                    threading.Thread(target=user32.ShowWindow, args=(hwnd, 1), daemon=True).start()
                    win.after(300, lambda: center_screen(win, w, h))
            win.after(every, check)
        except Exception:
            pass
    win.after(every, check)


def grab_free_while_minimized(root, every=1000):
    """A dialog's grab (it keeps the rest of the app from taking input) also eats the restore message a taskbar
    click sends to the main window. So when the main window gets minimized from outside (Win+D, Win+M, Show
    desktop) while a dialog is open, nothing could bring it back. While it is minimized the dialog lets go of its
    grab; once it's back, the dialog takes it again and comes to the front."""
    held = {"win": None}

    def minimized():
        try:
            return root.state() == "iconic"
        except tk.TclError:
            return False

    def check(_e=None):
        try:
            if minimized():
                g = root.grab_current()
                if g is not None and g is not root:
                    held["win"] = g
                    g.grab_release()
            elif held["win"] is not None:
                g, held["win"] = held["win"], None
                if g.winfo_exists():
                    g.deiconify()
                    g.lift()
                    _grab(g)
        except (tk.TclError, KeyError):
            held["win"] = None

    def poll():
        check()
        root.after(every, poll)

    for ev in ("<Unmap>", "<Map>"):
        root.bind(ev, lambda e: check() if e.widget is root else None, add="+")
    root.after(every, poll)


class ChoiceDialog(ctk.CTkToplevel):
    """Modal question with buttons: [(label, value, kind)]. .result after wait_window()."""

    def __init__(self, parent, title, message, choices, width=440):
        super().__init__(parent, fg_color=T.BG)
        prepare_dialog(self, parent, title)
        self.resizable(False, False)
        self.result = None
        card = ctk.CTkFrame(self, fg_color="transparent")
        card.pack(fill="both", expand=True, padx=24, pady=(22, 18))
        ctk.CTkLabel(card, text=title, font=T.font(17, "bold"), text_color=T.TEXT, anchor="w").pack(fill="x")
        ctk.CTkLabel(card, text=message, font=T.font(14), text_color=T.MUTED, anchor="w", justify="left",
                     wraplength=width - 50).pack(fill="x", pady=(6, 18))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x")
        for label, value, kind in reversed(choices):
            button(row, label, lambda v=value: self._pick(v), kind=kind).pack(side="right", padx=(8, 0))
        self.protocol("WM_DELETE_WINDOW", lambda: self._pick(None))
        self.bind("<Escape>", lambda e: self._pick(None))
        self.update_idletasks()
        center_on(self, parent, width, req_height(self))
        show_dialog(self)

    def _pick(self, value):
        self.result = value
        self.grab_release()
        self.destroy()

    @classmethod
    def ask(cls, parent, title, message, choices, width=440):
        d = cls(parent, title, message, choices, width)
        parent.wait_window(d)
        return d.result


# ---- thumbnails ------------------------------------------------------------------------
def _is_web(url):
    return isinstance(url, str) and url[:8].lower().startswith(("http://", "https://"))


class _WebOnlyRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _is_web(newurl):  # never on to ftp: or file:
            raise urllib.error.URLError("redirect to a non-web address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _web_only_opener():
    """An opener that speaks http and https only (urlopen also opens file: and ftp: addresses)."""
    opener = urllib.request.OpenerDirector()
    for h in (urllib.request.ProxyHandler(), urllib.request.HTTPHandler(), urllib.request.HTTPSHandler(),
              urllib.request.HTTPDefaultErrorHandler(), _WebOnlyRedirects(), urllib.request.HTTPErrorProcessor()):
        opener.add_handler(h)
    return opener


_WEB_ONLY = _web_only_opener()


class ThumbLoader:
    """Background thumbnail fetcher that keeps the UI responsive with long lists.

    - Newest request first (LIFO): what just scrolled into view loads before what scrolled past.
    - A request can carry wanted(): checked right before fetching, so rows that left the view are skipped.
    - Downloading, decoding, cropping and rounding all happen on worker threads; the UI thread only
      receives a finished PIL image (callback runs via call_soon).
    - Small LRU cache of finished images.
    """

    def __init__(self, call_soon, workers=6, cache_size=500):
        self.call_soon = call_soon
        self.cond = threading.Condition()
        self.stack = []
        self.pending = {}
        self.cache = OrderedDict()
        self.cache_size = cache_size
        self.stopped = False
        self.failed = {}  # key -> when it may be tried again (a failed load is not repeated at every redraw)
        self.local_keys = set()  # keys of images the app itself chose (a file picked by the user)
        for i in range(workers):
            threading.Thread(target=self._work, name=f"thumb{i}", daemon=True).start()

    RETRY_AFTER = 120  # seconds before a failed thumbnail is fetched again
    MAX_BYTES = 8 * 1024 * 1024  # of one downloaded image
    MAX_SECONDS = 25  # for one download, however slowly it trickles

    def request(self, url, px_size, callback, radius=8, wanted=None, local=False, episode=None):
        """callback(PIL image of px_size) on the UI thread. Returns True if it was answered from cache.

        url: an http(s) address. A file on this PC is loaded only with local=True, for a picture the app itself
        chose (the user's custom thumbnail): the text of a web page is never allowed to name a file."""
        if not url:
            return False
        key = (url, px_size, radius, episode)
        if not _is_web(url) and not (local and os.path.isabs(url)):
            return False
        with self.cond:
            retry = self.failed.get(key)
            if retry is not None:
                if time.monotonic() < retry:
                    return False
                del self.failed[key]
            img = self.cache.get(key)
            if img is not None:
                self.cache.move_to_end(key)
            elif key in self.pending:  # on its way already: no second load, and the redraws don't pile up callbacks
                if len(self.pending[key]) < 16:
                    self.pending[key].append((callback, wanted))
                return False
            else:
                self.pending[key] = [(callback, wanted)]
                if local:
                    self.local_keys.add(key)
                self.stack.append(key)
                self.cond.notify()
                return False
        callback(img)
        return True

    def _work(self):
        while True:
            with self.cond:
                while not self.stack and not self.stopped:
                    self.cond.wait()
                if self.stopped:
                    return
                key = self.stack.pop()
                waiters = self.pending.get(key, [])
                try:
                    still = any(w is None or w() for _cb, w in waiters)
                except Exception:
                    still = True
                if not still:
                    del self.pending[key]
                    continue
            img = self._load(*key[:3], local=key in self.local_keys, episode=key[3])
            with self.cond:
                waiters = self.pending.pop(key, [])
                self.local_keys.discard(key)
                if img is not None:
                    self.cache[key] = img
                    while len(self.cache) > self.cache_size:
                        self.cache.popitem(last=False)
                else:
                    now = time.monotonic()
                    if len(self.failed) > 2000:
                        self.failed = {k: t for k, t in self.failed.items() if t > now}
                    self.failed[key] = now + self.RETRY_AFTER
            if img is not None and waiters:
                self.call_soon(lambda w=waiters, i=img: [cb(i) for cb, _ in w])

    @staticmethod
    def _download(url, limit, seconds):
        """The bytes at an http(s) address (redirects too): at most `limit` of them, in at most `seconds`."""
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with _WEB_ONLY.open(req, timeout=15) as r:
            if int(r.headers.get("Content-Length") or 0) > limit:
                raise ValueError("too big")
            end, chunks, size = time.monotonic() + seconds, [], 0
            while True:
                chunk = r.read(65536)
                if not chunk:
                    return b"".join(chunks)
                size += len(chunk)
                if size > limit or time.monotonic() > end:
                    raise ValueError("too big or too slow")
                chunks.append(chunk)

    @staticmethod
    def _load(url, px_size, radius, local=False, episode=None):
        if episode and not local:
            if url == episode:
                from . import engine
                try:
                    url = engine.read_raw(episode).get("thumbnail")
                except Exception:
                    return None
            if url and url != episode:
                poster = ThumbLoader._load(url, px_size, radius)
                if poster is not None:
                    return poster
            try:
                from . import media
                source = media.fetch_source(episode)
                try:
                    frame = media.grab_frame(source, source.duration * 0.1, px_size)
                finally:
                    source.close()
                return ThumbLoader._fit(frame, px_size, radius) if frame is not None else None
            except Exception:
                return None
        try:
            w, h = px_size
            if local:  # an own image, shown whole
                with Image.open(url) as src:
                    src.draft("RGB", (w * 2, h * 2))
                    im = ImageOps.exif_transpose(src).convert("RGBA")
                im.thumbnail((w, h), Image.LANCZOS)
                back = Image.new("RGBA", (w, h), (12, 13, 18, 255))
                back.alpha_composite(im, ((w - im.width) // 2, (h - im.height) // 2))
                im = back.convert("RGB")
            elif _is_web(url):
                data = ThumbLoader._download(url, ThumbLoader.MAX_BYTES, ThumbLoader.MAX_SECONDS)
                im = Image.open(io.BytesIO(data)).convert("RGB")
            else:
                return None
            return ThumbLoader._fit(im, px_size, radius)
        except Exception:
            return None

    @staticmethod
    def _fit(im, px_size, radius):
        try:
            w, h = px_size
            src_ratio, dst_ratio = im.width / im.height, w / h  # cover-crop to the target aspect ratio
            if src_ratio > dst_ratio:
                nw = int(im.height * dst_ratio)
                im = im.crop(((im.width - nw) // 2, 0, (im.width + nw) // 2, im.height))
            else:
                nh = int(im.width / dst_ratio)
                im = im.crop((0, (im.height - nh) // 2, im.width, (im.height + nh) // 2))
            im = im.resize((w, h), Image.LANCZOS).convert("RGBA")
            mask = Image.new("L", (w, h), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=255)
            im.putalpha(mask)
            return im
        except Exception:
            return None

    def forget(self, url):
        """Load it again next time (an image file may have changed)."""
        with self.cond:
            for key in [k for k in self.cache if k[0] == url]:
                del self.cache[key]
            for key in [k for k in self.failed if k[0] == url]:
                del self.failed[key]

    def shutdown(self):
        with self.cond:
            self.stopped = True
            self.stack.clear()
            self.cond.notify_all()
