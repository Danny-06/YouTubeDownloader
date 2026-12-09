"""This app's own child processes: list them, and stop the ffmpeg ones when the app closes.

yt-dlp's converters (MP3, FLAC, merging…) run ffmpeg and don't watch the app's Cancel. When the window closes in
the middle of one, the app exits but that ffmpeg would go on, unseen, writing into the download's work folder.
"""

import ctypes
import os
import sys
from ctypes import wintypes


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]


def descendants(names=None):
    """[(pid, exe name)] of this process's children, their children… (only those whose lowercase exe name is in
    names, when given). [] where it can't be told."""
    if sys.platform != "win32":
        return []
    try:
        k32 = ctypes.windll.kernel32
        k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        snap = k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        procs = []
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            procs.append((entry.th32ProcessID, entry.th32ParentProcessID, entry.szExeFile))
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
        k32.CloseHandle(snap)
    except Exception:
        return []
    mine, found = {os.getpid()}, []
    changed = True
    while changed:
        changed = False
        for pid, ppid, exe in procs:
            if ppid in mine and pid not in mine:
                mine.add(pid)
                changed = True
                if names is None or exe.lower() in names:
                    found.append((pid, exe))
    return found


def ffmpeg_children():
    return [p for p in descendants() if p[1].lower().startswith("ffmpeg")]


def stop_ffmpeg():
    """Ends every ffmpeg this app started (when it closes). Returns how many."""
    n = 0
    for pid, _exe in ffmpeg_children():
        try:
            h = ctypes.windll.kernel32.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
            if h:
                if ctypes.windll.kernel32.TerminateProcess(h, 1):
                    n += 1
                ctypes.windll.kernel32.CloseHandle(h)
        except Exception:
            pass
    return n
