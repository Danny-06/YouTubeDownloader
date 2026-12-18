"""Put back files the exe unpacked at start if something deletes them while the app runs.

The one-file exe unpacks Python, Tk, ffmpeg, the HTTPS certificates and the rest into a folder and runs from there.
Temp cleaners (Storage Sense, cleanup tools) can empty that folder while the app is open; only files in use
survive, and the app then fails in odd ways (no web requests, no ffmpeg). Every file is still inside the exe, so
check() rewrites the missing ones from it. ensure() is called before yt-dlp and ffmpeg are used, and a background
thread checks every 15 s; downloads check as they go. At start, folders left by copies closed by force are deleted.
"""

import os
import shutil
import struct
import sys
import threading
import time
import zlib

_COOKIE_MAGIC = b"MEI\014\013\012\013\016"
_COOKIE_FORMAT = "!8sIIII64s"  # magic, archive length, TOC offset, TOC length, python version, python dll name
_ENTRY_FORMAT = "!IIIIBc"  # entry length, data offset, data length, unpacked length, compressed, type
_UNPACKED_TYPES = {"b", "x", "Z"}  # binaries and data files: what the bootloader writes to the folder

_lock = threading.Lock()
_entries = None  # [(name, offset in the exe, stored length, compressed)] or [] when unavailable
_last = 0.0
on_restore = None  # called with the number of files put back (from any thread)


def active():
    return bool(getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None))


def _read_entries(exe):
    with open(exe, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        tail = min(size, 64 * 1024)
        f.seek(size - tail)
        buf = f.read(tail)
        at = buf.rfind(_COOKIE_MAGIC)
        if at < 0:
            return []
        length = struct.calcsize(_COOKIE_FORMAT)
        _magic, archive_length, toc_offset, toc_length, _pyver, _pylib = struct.unpack(
            _COOKIE_FORMAT, buf[at:at + length])
        start = size - tail + at + length - archive_length
        f.seek(start + toc_offset)
        toc = f.read(toc_length)
    entries, pos, head = [], 0, struct.calcsize(_ENTRY_FORMAT)
    while pos + head <= len(toc):
        entry_length, offset, stored, _unpacked, compressed, kind = struct.unpack(_ENTRY_FORMAT, toc[pos:pos + head])
        name = toc[pos + head:pos + entry_length].rstrip(b"\0").decode("utf-8")
        pos += entry_length
        if kind.decode("ascii") in _UNPACKED_TYPES:
            entries.append((name, start + offset, stored, compressed))
    return entries


def check():
    """Rewrite every unpacked file that's missing. Returns how many were put back."""
    global _entries
    if not active():
        return 0
    with _lock:
        if _entries is None:
            try:
                _entries = _read_entries(sys.executable)
            except (OSError, struct.error, UnicodeDecodeError):
                _entries = []
        base = sys._MEIPASS
        missing = [e for e in _entries if not os.path.exists(os.path.join(base, e[0]))]
        if not missing:
            return 0
        restored = 0
        try:
            with open(sys.executable, "rb") as exe:
                for name, offset, stored, compressed in missing:
                    path = os.path.join(base, name)
                    try:
                        exe.seek(offset)
                        data = exe.read(stored)
                        if compressed:
                            data = zlib.decompress(data)
                        os.makedirs(os.path.dirname(path), exist_ok=True)
                        tmp = f"{path}.{os.getpid()}.tmp"
                        with open(tmp, "wb") as out:
                            out.write(data)
                        os.replace(tmp, path)
                        restored += 1
                    except (OSError, zlib.error):
                        pass
        except OSError:
            return 0
    if restored and on_restore:
        try:
            on_restore(restored)
        except Exception:
            pass
    return restored


def ensure():
    """check(), at most every few seconds: cheap enough to call before each use of yt-dlp or ffmpeg."""
    global _last
    if not active() or time.monotonic() - _last < 2:
        return
    _last = time.monotonic()
    check()


LEFTOVER_AGE = 600  # seconds: a younger unpack folder may belong to a copy that is still starting


def _recent(path):
    """Whether the folder (or a file in its top level) changed in the last LEFTOVER_AGE seconds. A copy started a
    moment ago unpacks one file at a time, so its folder can be renamed between two files: renaming alone would
    take it away from under it ("Failed to extract …: fopen: No such file or directory")."""
    now = time.time()
    try:
        times = [os.stat(path).st_mtime, os.stat(path).st_ctime]
        with os.scandir(path) as it:
            times += [e.stat(follow_symlinks=False).st_mtime for e in it]
    except OSError:
        return True  # (can't tell: leave it)
    return now - max(times) < LEFTOVER_AGE


def remove_leftovers():
    """Delete unpack folders that an earlier copy left behind (closed by force or crashed: its own clean-up never
    ran). Only in the app's own runtime folder, and only folders no running copy uses: Windows refuses to rename
    a folder whose files are open, so a folder that can be renamed is unused."""
    if not active():
        return 0
    here = os.path.normcase(os.path.abspath(sys._MEIPASS))
    parent = os.path.dirname(here)
    if os.path.basename(parent).lower() != "runtime":  # unpacked somewhere shared (Temp): leave others alone
        return 0
    removed = 0
    try:
        names = os.listdir(parent)
    except OSError:
        return 0
    for name in names:
        path = os.path.join(parent, name)
        if not name.startswith("_MEI") or os.path.normcase(os.path.abspath(path)) == here or not os.path.isdir(path):
            continue
        if _recent(path):  # another copy may be unpacking into it right now (no file open between two files)
            continue
        if not name.endswith(".old"):
            try:
                os.rename(path, path + ".old")  # fails while another copy runs from it
            except OSError:
                continue
            path += ".old"
        shutil.rmtree(path, ignore_errors=True)
        removed += not os.path.exists(path)
    return removed


def start(every=15):
    """Check now and then every `every` seconds in the background (after clearing leftover folders)."""
    if not active():
        return

    def loop():
        try:
            remove_leftovers()
        except Exception:
            pass
        while True:
            try:
                check()
            except Exception:
                pass
            time.sleep(every)
    threading.Thread(target=loop, daemon=True, name="self-repair").start()
