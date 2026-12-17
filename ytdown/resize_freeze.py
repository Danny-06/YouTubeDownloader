"""Window content keeps its layout while the window is resized by hand, and is laid out once at the end (2026-12-13).

Dragging a window's edge or corner made Tk lay out and redraw every widget for every pixel of the drag (each size
step is a WM_WINDOWPOSCHANGED that Tk turns into <Configure> events and a full geometry pass, CustomTkinter then
redraws its canvases): resizing felt slow in every app (user 2026-12-13). `install(root)` subclasses the frame (the Win32
window that has the border) of every window of the app as it is shown:
- while Windows' move/size loop runs (WM_ENTERSIZEMOVE .. WM_EXITSIZEMOVE), a WM_WINDOWPOSCHANGED that changes the
  size is not passed on to Tk: Tk keeps its old size and place and lays nothing out (a left / top edge moves the
  window too: that move is held back as well, passing it on cost as much as the layout, 2026-12-17). A plain move
  (title bar drag) is passed on as it is (Tk must know where the window is, for menus and dialogs);
- the part of the window the content doesn't cover yet is painted with the window's background colour;
- at WM_EXITSIZEMOVE Tk is told the window's real place and size once (a WM_WINDOWPOSCHANGED built from it), so the
  layout runs one time, at the final size.
Maximize / restore / snapping by keyboard happen outside the size loop and are passed on as before. Nothing Tk is
called inside the window procedure: the background colour is read on Tk's own thread (`_refresh_colour`).
Same file in VRC Bundle Uploader, VRC Ripper, YouTube Downloader and Video Converter: keep them identical.
"""

import ctypes
import os
import sys
from ctypes import wintypes

_WM_ERASEBKGND = 0x0014
_WM_WINDOWPOSCHANGING = 0x0046
_WM_WINDOWPOSCHANGED = 0x0047
_SWP_NOREDRAW = 0x0008
_RDW_INVALIDATE = 0x0001
_RDW_ERASE = 0x0004
_RDW_FRAME = 0x0400
_RDW_NOCHILDREN = 0x0040
_WM_ENTERSIZEMOVE = 0x0231
_WM_EXITSIZEMOVE = 0x0232
_WM_NCDESTROY = 0x0082
_GWLP_WNDPROC = -4
_SWP_NOSIZE = 0x0001
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010

_WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _WindowPos(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("hwndInsertAfter", wintypes.HWND), ("x", ctypes.c_int), ("y", ctypes.c_int),
                ("cx", ctypes.c_int), ("cy", ctypes.c_int), ("flags", wintypes.UINT)]


_hooked = {}       # frame hwnd -> _Hook (Python must keep the procedure alive)
_set_up = False


class _Hook:
    def __init__(self):
        self.window = None
        self.procedure = None
        self.previous = None
        self.sizing = False        # inside Windows' move/size loop
        self.held_back = False     # a size change was kept from Tk during this loop
        self.colour = 0x00202020   # COLORREF (0x00bbggrr) of the window's background
        self.brush = None


def _api():
    global _set_up
    user32 = ctypes.windll.user32
    if not _set_up:
        user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        user32.SetWindowLongPtrW.restype = ctypes.c_void_p
        user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallWindowProcW.restype = ctypes.c_ssize_t
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), ctypes.c_void_p]
        user32.RedrawWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
        ctypes.windll.gdi32.CreateSolidBrush.restype = ctypes.c_void_p
        ctypes.windll.gdi32.CreateSolidBrush.argtypes = [wintypes.DWORD]
        ctypes.windll.gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
        _set_up = True
    return user32


def _frame(window) -> int:
    try:
        return int(window.wm_frame(), 16)
    except Exception:  # noqa: BLE001
        return 0


def install(root) -> None:
    """Every window of `root`'s app (the main window and every dialog, now and later) keeps its layout while it is
    resized by hand (see the module docstring). Call once, after the main window is made. A window is hooked when it
    is shown (<Map>), so a frame Tk recreates (a window restored from minimized) is hooked again."""
    if sys.platform != "win32" or os.environ.get("RESIZE_FREEZE_OFF"):   # the env var: tests compare with it off
        return
    try:
        for window_class in ("Tk", "Toplevel"):
            root.bind_class(window_class, "<Map>", _on_map, add="+")
        _on_map(None, root)
        root.after(1000, _refresh_colours, root)
    except Exception:  # noqa: BLE001 - only a speed-up: the app works without it
        pass


def _on_map(event, window=None):
    try:
        window = window or event.widget
        if window.winfo_toplevel() is not window or window.wm_overrideredirect():
            return   # a widget inside a window, or a tooltip / popup menu (never resized by hand)
        _hook(window)
    except Exception:  # noqa: BLE001
        pass


def _colour_of(window) -> int:
    r, g, b = (v >> 8 for v in window.winfo_rgb(window.cget("background")))
    return r | (g << 8) | (b << 16)


def _set_colour(hook, colour) -> None:
    if colour != hook.colour or not hook.brush:
        old = hook.brush
        hook.brush = ctypes.windll.gdi32.CreateSolidBrush(colour)
        hook.colour = colour
        if old:
            ctypes.windll.gdi32.DeleteObject(old)


def _refresh_colours(root) -> None:
    """The background colours for the not-yet-laid-out part, read on Tk's thread (a theme change changes them)."""
    for hook in list(_hooked.values()):
        try:
            if hook.window.winfo_exists():
                _set_colour(hook, _colour_of(hook.window))
        except Exception:  # noqa: BLE001
            continue
    try:
        root.after(1000, _refresh_colours, root)
    except Exception:  # noqa: BLE001 - the app is closing
        pass


def _hook(window) -> None:
    hwnd = _frame(window)
    if not hwnd or hwnd in _hooked:
        return
    user32 = _api()
    hook = _Hook()
    hook.window = window
    try:
        _set_colour(hook, _colour_of(window))
    except Exception:  # noqa: BLE001
        pass

    def procedure(h, message, wparam, lparam):
        try:
            if message == _WM_ENTERSIZEMOVE:
                hook.sizing, hook.held_back = True, False
            elif message == _WM_WINDOWPOSCHANGING and hook.sizing and lparam:
                pos = ctypes.cast(lparam, ctypes.POINTER(_WindowPos)).contents
                if not pos.flags & _SWP_NOSIZE:
                    # Tk's window classes have CS_HREDRAW | CS_VREDRAW: every size step repainted every widget (Tk
                    # redrew all of them, CustomTkinter's canvases too) though nothing was laid out. No repaint by
                    # Windows; only the uncovered part is painted, after the change (WM_WINDOWPOSCHANGED below).
                    pos.flags |= _SWP_NOREDRAW
            elif message == _WM_WINDOWPOSCHANGED and hook.sizing and lparam:
                pos = ctypes.cast(lparam, ctypes.POINTER(_WindowPos)).contents
                if not pos.flags & _SWP_NOSIZE:
                    hook.held_back = True
                    # the frame's border and the part the content doesn't cover (children are clipped out)
                    user32.RedrawWindow(h, None, None, _RDW_INVALIDATE | _RDW_ERASE | _RDW_FRAME | _RDW_NOCHILDREN)
                    # Moved and resized together (left / top edge) included: Tk learns neither until the drop. Passing
                    # it the new place (with SWP_NOSIZE) made a left-edge drag cost 1.7-2.5 s of CPU per 60 steps
                    # against 0.06 s for the right edge (2026-12-17, user: "from the left is really slow"); a plain
                    # move (title bar) is cheap and still passed on below.
                    return 0
            elif message == _WM_ERASEBKGND and hook.sizing and hook.held_back and hook.brush:
                r = wintypes.RECT()
                if user32.GetClientRect(h, ctypes.byref(r)):
                    user32.FillRect(wintypes.HDC(wparam), ctypes.byref(r), hook.brush)
                    return 1
            elif message == _WM_EXITSIZEMOVE:
                result = user32.CallWindowProcW(hook.previous, h, message, wparam, lparam)
                was_held = hook.sizing and hook.held_back
                hook.sizing = hook.held_back = False
                if was_held:
                    r = wintypes.RECT()
                    if user32.GetWindowRect(h, ctypes.byref(r)):
                        final = _WindowPos(h, None, r.left, r.top, r.right - r.left, r.bottom - r.top,
                                           _SWP_NOZORDER | _SWP_NOACTIVATE)
                        user32.CallWindowProcW(hook.previous, h, _WM_WINDOWPOSCHANGED, 0, ctypes.addressof(final))
                return result
            elif message == _WM_NCDESTROY:
                if _hooked.get(h) is hook:
                    del _hooked[h]
                if hook.brush:
                    ctypes.windll.gdi32.DeleteObject(hook.brush)
                    hook.brush = None
        except Exception:  # noqa: BLE001 - never raise inside a window procedure: pass the message on
            pass
        return user32.CallWindowProcW(hook.previous, h, message, wparam, lparam)

    hook.procedure = _WNDPROC(procedure)
    _hooked[hwnd] = hook
    before = user32.SetWindowLongPtrW(hwnd, _GWLP_WNDPROC, ctypes.cast(hook.procedure, ctypes.c_void_p))
    if not before:
        del _hooked[hwnd]
        return
    hook.previous = before
