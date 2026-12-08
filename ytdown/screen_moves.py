"""Moving a window to a screen with other display scaling, without crashing (2026-12-08).

CustomTkinter checks every 0.1 s whether a window's screen scaling changed and, the moment it did, rescales every
widget of that window and sets a new window size. Dragging the window from the 100% monitor back to the 125% laptop
screen crashed the app inside Tk (tk86t.dll access violation, user's test: also with the code from before), because
that rescale ran in the middle of Windows' drag loop, while Windows was resizing the same window to its own suggested
size for the new screen.

`install()` (before the first window):
- CustomTkinter's scaling check skips its turn while a window is being dragged: Windows' move/size loop
  (GUI_INMOVESIZE, mouse / touchpad / pen / keyboard moves), the left mouse button held, or the window still moving
  since the last check. The rescale then runs once, after the drop, outside the drag loop, and without
  CustomTkinter's fade (which made Tk recreate the window's frame: second test still crashed, and the size hook was
  gone on the way back).
- Every CustomTkinter window answers Windows' WM_GETDPISCALEDSIZE ("what size for the new scaling?") with the inside
  size it has (plus the new screen's border), so Windows doesn't resize it during the drag; CustomTkinter sizes it
  for the new screen after the drop. Windows asks only per-monitor v2 windows, so the process is made v2 before
  CustomTkinter sets v1 (under v1 Windows itself resized the window mid-drag and CustomTkinter then scaled that size
  again after the drop: the crash in the user's tests, confirmed fixed by a real drag 2026-12-08).
Same approach as VRC Bundle Uploader's live re-layout (dpi.keep_size_on_dpi_change).
"""

import ctypes
import os
import sys
import time
from ctypes import wintypes

import customtkinter as ctk

_WM_GETDPISCALEDSIZE = 0x02E4
_GWLP_WNDPROC = -4
_GUI_INMOVESIZE = 0x2
_installed = False
_hooked = {}       # frame window -> (our window procedure, the previous one): Python must keep ours alive
_last_rects = {}   # CustomTkinter window -> its frame's rect at the last check
_settled_sizes = {}   # CustomTkinter window -> its CustomTkinter size (at 100%) to keep through screen changes
_after_rescale = {}   # CustomTkinter window -> its size at the first check after the start or the last rescale
_DEBUG = os.environ.get("YTD_SCREEN_DEBUG", "")   # tests: a file to log the size messages and rescales to
_debug_lines = []


def _debug(text):
    if _DEBUG:
        _debug_lines.append(f"{time.perf_counter():10.3f} {text}")


def _flush_debug():
    if _DEBUG and _debug_lines:
        with open(_DEBUG, "a", encoding="utf-8") as f:
            f.write("\n".join(_debug_lines) + "\n")
        _debug_lines.clear()


class _GuiThreadInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
                ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND), ("rcCaret", wintypes.RECT)]


def _frame(window):
    """The top-level (frame) window of a Tk window."""
    try:
        return int(window.wm_frame(), 16)
    except Exception:  # noqa: BLE001
        return 0


def _rect(hwnd):
    r = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _being_moved(windows) -> bool:
    """A drag in progress: Windows' move loop, the left button held, or a window moved since the last check."""
    user32 = ctypes.windll.user32
    if user32.GetAsyncKeyState(0x01) & 0x8000:
        return True
    info = _GuiThreadInfo()
    info.cbSize = ctypes.sizeof(_GuiThreadInfo)
    if user32.GetGUIThreadInfo(0, ctypes.byref(info)) and info.flags & _GUI_INMOVESIZE:
        return True
    moved = False
    for window in [w for w in _last_rects if w not in windows]:
        del _last_rects[window]   # closed windows
    for sizes in (_settled_sizes, _after_rescale):
        for window in [w for w in sizes if w not in windows]:
            del sizes[window]
    for window in windows:
        try:
            if not window.winfo_exists():
                continue
        except Exception:  # noqa: BLE001
            continue
        hwnd = _frame(window)
        if not hwnd:
            continue
        rect = _rect(hwnd)
        if _last_rects.get(window) not in (None, rect):
            moved = True
        _last_rects[window] = rect
    return moved


def _hook_size(window) -> None:
    """Answer WM_GETDPISCALEDSIZE with the window's current size (see the module docstring)."""
    hwnd = _frame(window)
    if not hwnd or hwnd in _hooked:
        return
    user32 = ctypes.windll.user32
    user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    user32.SetWindowLongPtrW.restype = ctypes.c_void_p
    user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallWindowProcW.restype = ctypes.c_ssize_t
    user32.AdjustWindowRectExForDpi.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD, wintypes.BOOL,
                                                wintypes.DWORD, wintypes.UINT]
    user32.AdjustWindowRectExForDpi.restype = wintypes.BOOL
    proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    def procedure(h, message, wparam, lparam):
        if _DEBUG:
            try:
                if message == 0x02E0:   # WM_DPICHANGED
                    r = ctypes.cast(lparam, ctypes.POINTER(wintypes.RECT)).contents
                    _debug(f"{h} WM_DPICHANGED dpi {wparam & 0xFFFF} suggested {r.right - r.left}x{r.bottom - r.top}")
                elif message == 0x0046:  # WM_WINDOWPOSCHANGING
                    class WP(ctypes.Structure):
                        _fields_ = [("hwnd", wintypes.HWND), ("after", wintypes.HWND), ("x", ctypes.c_int),
                                    ("y", ctypes.c_int), ("cx", ctypes.c_int), ("cy", ctypes.c_int), ("flags", wintypes.UINT)]
                    wp = ctypes.cast(lparam, ctypes.POINTER(WP)).contents
                    if not wp.flags & 0x0001:   # not SWP_NOSIZE
                        _debug(f"{h} WINDOWPOSCHANGING size {wp.cx}x{wp.cy} flags {wp.flags:#x}")
                elif message == 0x0024:  # WM_GETMINMAXINFO
                    pts = ctypes.cast(lparam, ctypes.POINTER(wintypes.POINT * 5)).contents
                    _debug(f"{h} GETMINMAXINFO min {pts[3].x}x{pts[3].y} max {pts[4].x}x{pts[4].y}")
            except Exception:  # noqa: BLE001
                pass
        if message == _WM_GETDPISCALEDSIZE and lparam:
            _debug(f"{h} WM_GETDPISCALEDSIZE dpi {wparam} -> keeping the inside size")
            try:
                # The same inside (client) size plus the new screen's border: keeping the outer size gave the inside
                # the border difference, which CustomTkinter recorded (window 1 px wider per round trip).
                r = wintypes.RECT()
                if user32.GetClientRect(h, ctypes.byref(r)):
                    style = user32.GetWindowLongW(h, -16)
                    ex_style = user32.GetWindowLongW(h, -20)
                    has_menu = bool(user32.GetMenu(h))
                    if not user32.AdjustWindowRectExForDpi(ctypes.byref(r), style & 0xFFFFFFFF, has_menu,
                                                           ex_style & 0xFFFFFFFF, wparam):
                        user32.GetWindowRect(h, ctypes.byref(r))
                    size = ctypes.cast(lparam, ctypes.POINTER(wintypes.SIZE)).contents
                    size.cx, size.cy = r.right - r.left, r.bottom - r.top
                    return 1
            except Exception:  # noqa: BLE001 - never raise inside a window procedure: Windows' default then
                pass
        return user32.CallWindowProcW(_hooked[hwnd][1], h, message, wparam, lparam)

    ours = proc_type(procedure)
    _hooked[hwnd] = (ours, None)
    before = user32.SetWindowLongPtrW(ctypes.c_void_p(hwnd), _GWLP_WNDPROC, ctypes.cast(ours, ctypes.c_void_p))
    if not before:
        del _hooked[hwnd]
        return
    _hooked[hwnd] = (ours, before)


def install() -> None:
    global _installed
    if _installed or sys.platform != "win32":
        return
    _installed = True
    # Per-monitor v2, before CustomTkinter sets v1 (its own SetProcessDpiAwareness(2) then fails harmlessly): only v2
    # windows are asked WM_GETDPISCALEDSIZE. Under v1 Windows resized the window itself mid-drag (debug log
    # 2026-12-08: no WM_GETDPISCALEDSIZE, 1243x931 -> 994x745 at the screen edge), and CustomTkinter then scaled that
    # already-scaled size again after the drop (1555x1167 on the laptop, then the crash).
    try:
        user32 = ctypes.windll.user32
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
        ok = user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        _debug(f"per-monitor v2 {'set' if ok else 'NOT set'}")
    except Exception:  # noqa: BLE001 - older Windows: CustomTkinter's v1 stays
        pass
    ctk.ScalingTracker.check_dpi_scaling = classmethod(_check_dpi_scaling)


def _check_dpi_scaling(cls):
    """CustomTkinter's ScalingTracker.check_dpi_scaling (5.2), changed: skips its turn while a window is being dragged
    (see the module docstring), and doesn't make the window see-through during the rescale. That fade
    (attributes -alpha 0.15, then 1) makes Tk destroy and recreate the window's frame (a layered window), which took
    the size hook away (the window was resized again on the way back) and is the likely Tk crash."""
    windows = list(cls.window_widgets_dict)
    for window in windows:   # hook new frame windows (Tk makes one when a minimized window is restored)
        try:
            if window.winfo_exists():
                _hook_size(window)
        except Exception:  # noqa: BLE001
            pass
    try:
        moving = _being_moved(windows)
    except Exception:  # noqa: BLE001
        moving = False
    if _DEBUG and moving != getattr(_check_dpi_scaling, "_was_moving", None):
        _check_dpi_scaling._was_moving = moving
        _debug(f"moving {moving}")
    new_scaling_detected = False
    if not moving:
        for window in windows:
            try:
                if not window.winfo_exists() or window.state() == "iconic":
                    continue
                current = cls.get_window_dpi_scaling(window)
                zoomed = window.state() == "zoomed"
                if current == cls.window_dpi_scaling_dict[window]:
                    size = (window._current_width, window._current_height)
                    if window not in _after_rescale:   # first look since the start or a rescale
                        _after_rescale[window] = size
                        if not zoomed:
                            _settled_sizes.setdefault(window, size)
                    elif not zoomed and _after_rescale[window] != size:
                        # resized on this screen (by the user or the app): the size to keep through the next change.
                        # The first size after a rescale doesn't count: on a screen other than the main one Tk works
                        # out the border for the main screen's scaling, so the inside comes out a few pixels off
                        # (980 -> 982 on the 100% monitor), and keeping that grew the window 1 px per round trip.
                        _debug(f"resized {size[0]}x{size[1]} at {current}")
                        _settled_sizes[window] = size
                    _after_rescale[window] = size
                    continue
                _debug(f"CTk rescale {cls.window_dpi_scaling_dict[window]} -> {current} for {window}")
                settled = _settled_sizes.get(window)
                if settled and not zoomed:
                    # the border has another width on the new screen, so the inside changed by a few pixels when it
                    # crossed, and CustomTkinter recorded that (1 px wider per round trip): back to the settled size
                    window._current_width, window._current_height = settled
                _after_rescale.pop(window, None)
                cls.window_dpi_scaling_dict[window] = current
                window.block_update_dimensions_event()
                cls.update_scaling_callbacks_for_window(window)
                window.unblock_update_dimensions_event()
                new_scaling_detected = True
            except Exception:  # noqa: BLE001 - one closed window must not stop the loop
                continue
    _flush_debug()
    for app in list(cls.window_widgets_dict):   # the next turn, on any window that still exists
        try:
            app.after(cls.loop_pause_after_new_scaling if new_scaling_detected else cls.update_loop_interval,
                      cls.check_dpi_scaling)
            return
        except Exception:  # noqa: BLE001
            continue
