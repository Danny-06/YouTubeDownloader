"""yt-dlp lives next to the exe as a separate, replaceable file: `yt-dlp` (the official platform-independent
release, a zip of the yt_dlp package that Python can import directly).

Replace that file with a newer release, or use Help > Update yt-dlp, to update without rebuilding the app.
This module must not import yt_dlp (it runs before yt_dlp is on the path).
"""

import hashlib
import json
import os
import sys
import urllib.request
import zipfile

FILE = "yt-dlp"
RELEASES = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
DOWNLOAD = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/"
USER_AGENT = "YouTubeDownloader-app"


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def zip_path():
    return os.path.join(app_dir(), FILE)


def pending_path():
    return zip_path() + ".new"


def is_valid(path):
    """A real yt-dlp release: a zip archive containing the yt_dlp package."""
    try:
        with zipfile.ZipFile(path) as z:
            return "yt_dlp/__init__.py" in z.namelist() and "yt_dlp/version.py" in z.namelist()
    except (OSError, zipfile.BadZipFile):
        return False


def setup():
    """Call before anything imports yt_dlp. Returns the path in use, or None (then the installed package)."""
    path, new = zip_path(), pending_path()
    if os.path.isfile(new):
        if is_valid(new):
            try:
                os.replace(new, path)
            except OSError:
                pass  # still in use: try again next start
        else:
            try:
                os.remove(new)
            except OSError:
                pass
    if os.path.isfile(path) and is_valid(path):
        sys.path.insert(0, _own_copy(path))
        return path
    return None


def run_dir():
    return os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "YouTubeDownloader", "yt-dlp-in-use")


def _alive(pid):
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes

    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = ctypes.c_ulong()
        return bool(k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
    finally:
        k.CloseHandle(ctypes.c_void_p(h))


def _own_copy(path):
    """A copy of the yt-dlp file for this run, which is what gets imported. Python reads a zip's table once and
    later imports trust it: when another window (or Update yt-dlp in it) replaced the shared file meanwhile, this one
    would fail on its next import. Copies of copies that ended are removed; the shared file when copying fails."""
    folder = run_dir()
    try:
        os.makedirs(folder, exist_ok=True)
        for name in os.listdir(folder):
            pid = name.split(".")[0]
            if pid.isdigit() and int(pid) != os.getpid() and not _alive(int(pid)):
                try:
                    os.remove(os.path.join(folder, name))
                except OSError:
                    pass
        own = os.path.join(folder, f"{os.getpid()}.zip")
        import shutil

        shutil.copyfile(path, own + ".part")
        os.replace(own + ".part", own)
        return own if is_valid(own) else path
    except OSError:
        return path


def needed():
    """True when running as the exe without a usable yt-dlp file (the exe doesn't contain yt-dlp)."""
    return getattr(sys, "frozen", False) and not (os.path.isfile(zip_path()) and is_valid(zip_path()))


def _get(url, timeout=30):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=timeout)


def latest_version():
    """Newest release tag on GitHub, e.g. '2026.11.10'."""
    with _get(RELEASES) as r:
        return json.load(r)["tag_name"]


def version_key(v):
    return tuple(int(p) if p.isdigit() else 0 for p in str(v).split("."))


def download(dest, on_progress=None):
    """Download the latest yt-dlp release to dest, verified against the release's SHA-256 list."""
    with _get(DOWNLOAD + "SHA2-256SUMS") as r:
        sums = r.read().decode("utf-8", "replace")
    expected = next((line.split()[0] for line in sums.splitlines()
                     if len(line.split()) == 2 and line.split()[1].lstrip("*") == FILE), None)
    if not expected:
        raise RuntimeError("Couldn't find the checksum of the yt-dlp release")
    tmp = dest + ".part"
    h = hashlib.sha256()
    with _get(DOWNLOAD + FILE, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            got += len(chunk)
            if on_progress and total:
                on_progress(got / total)
    if h.hexdigest().lower() != expected.lower():
        os.remove(tmp)
        raise RuntimeError("The downloaded yt-dlp didn't match its checksum, so it wasn't used")
    if not is_valid(tmp):
        os.remove(tmp)
        raise RuntimeError("The downloaded file isn't a yt-dlp release")
    os.replace(tmp, dest)
    return dest


def restart(*args):
    """Start a fresh copy of the app (the caller then closes this one, unless it's a new window)."""
    import subprocess

    if getattr(sys, "frozen", False):
        # a copy started from inside this one would reuse this copy's unpacked _MEI folder (PyInstaller passes it on
        # in the environment): closing this one then can't delete it ("Failed to remove temporary directory") or
        # takes files away from the other. Reset: the new copy unpacks its own folder, as if started by hand
        env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
        subprocess.Popen([sys.executable, *args], close_fds=True, env=env)
    else:
        subprocess.Popen([sys.executable, os.path.join(app_dir(), "ytdl_app.py"), *args], close_fds=True)


def first_run_window():
    """The exe was started without the yt-dlp file: offer to download it. Returns True when it's there."""
    import queue
    import threading
    import tkinter as tk

    import customtkinter as ctk

    ctk.set_appearance_mode("dark")
    root = ctk.CTk()
    from .version import VERSION

    root.title(f"YouTube Downloader v{VERSION}")
    root.geometry("520x250")
    root.resizable(False, False)
    from . import opening_window

    opening_window.close_when_shown(root)
    ok = {"done": False}
    ctk.CTkLabel(root, text="yt-dlp is needed", font=("Segoe UI", 18, "bold"), anchor="w").pack(
        fill="x", padx=24, pady=(22, 4))
    msg = ctk.CTkLabel(root, text=f"This app downloads with yt-dlp, which is kept as a separate file next to the "
                                  f"app so it can be updated on its own. It wasn't found in:\n{app_dir()}",
                       font=("Segoe UI", 12), justify="left", anchor="w", wraplength=470)
    msg.pack(fill="x", padx=24)
    bar = ctk.CTkProgressBar(root, height=6)
    bar.set(0)
    status = ctk.CTkLabel(root, text="", font=("Segoe UI", 12), anchor="w")
    row = ctk.CTkFrame(root, fg_color="transparent")
    row.pack(side="bottom", fill="x", padx=24, pady=18)

    def finish(error):
        if error:
            status.configure(text=error, text_color="#f07178")
            go.configure(state="normal", text="Try again")
            return
        ok["done"] = True
        root.destroy()

    def start():
        go.configure(state="disabled")
        bar.pack(fill="x", padx=24, pady=(16, 4))
        status.pack(fill="x", padx=24)
        status.configure(text="Downloading the latest yt-dlp from GitHub…", text_color=("gray20", "gray80"))

        # (the worker only puts what happened in a queue: Tk may only be called from its own thread)
        events = queue.Queue()

        def work():
            try:
                download(zip_path(), lambda f: events.put((bar.set, f)))
                events.put((finish, None))
            except Exception as ex:
                events.put((finish, f"Couldn't download it: {ex}"))

        def poll():
            try:
                while True:
                    fn, arg = events.get_nowait()
                    fn(arg)
                    if fn is finish:
                        return
            except queue.Empty:
                pass
            except tk.TclError:
                return
            root.after(50, poll)
        threading.Thread(target=work, daemon=True).start()
        root.after(50, poll)

    go = ctk.CTkButton(row, text="Download yt-dlp", command=start, width=150)
    go.pack(side="right")
    ctk.CTkButton(row, text="Quit", command=root.destroy, width=80, fg_color="transparent",
                  border_width=1).pack(side="right", padx=(0, 8))
    try:
        root.mainloop()
    except tk.TclError:
        pass
    return ok["done"]


__all__ = ["setup", "needed", "zip_path", "pending_path", "latest_version", "version_key", "download", "restart",
           "first_run_window", "is_valid", "app_dir"]
