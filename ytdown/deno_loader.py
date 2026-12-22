"""deno.exe, optional: next to the app it lets yt-dlp solve YouTube's JavaScript checks when YouTube holds formats
back (engine.js_runtime). Help > Download deno gets it from Deno's official GitHub releases, checked against the
release's SHA-256, or updates or removes it. The app looks for it only when a read needs it.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
import zipfile

from .ytdlp_loader import USER_AGENT, app_dir

FILE = "deno.exe"
ASSET = "deno-x86_64-pc-windows-msvc.zip"  # (the x64 build runs on ARM Windows too)
RELEASES = "https://api.github.com/repos/denoland/deno/releases/latest"
DOWNLOAD = "https://github.com/denoland/deno/releases/latest/download/"
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def path():
    return os.path.join(app_dir(), FILE)


def pending_path():
    """Where a new deno waits when the old one was running at the moment it was replaced (put in place by take_new)."""
    return path() + ".new"


def take_new():
    """Put a waiting new deno in place (engine.find_deno calls this before using deno)."""
    new = pending_path()
    if os.path.isfile(new):
        try:
            os.replace(new, path())
        except OSError:
            pass  # still running: next time


def installed_version():
    """'2.9.9' for the deno next to the app; None when there is none or it doesn't run."""
    take_new()
    return version_of(path())


def version_of(exe):
    if not os.path.isfile(exe):
        return None
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30,
                             creationflags=NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.match(r"deno (\d+(?:\.\d+)+)", out or "")
    return m.group(1) if m else None


def _get(url, timeout=30):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=timeout)


def latest_version():
    """Newest release on GitHub, e.g. '2.9.9'."""
    with _get(RELEASES) as r:
        return json.load(r)["tag_name"].lstrip("v")


def version_key(v):
    return tuple(int(p) if p.isdigit() else 0 for p in str(v).split("."))


def expected_sha256(text):
    """The checksum in a deno .sha256sum file: PowerShell's Get-FileHash listing ("Hash : EFDE...") or the usual
    "<hash>  <name>" line."""
    m = re.search(r"\b([0-9A-Fa-f]{64})\b", text or "")
    return m.group(1).lower() if m else None


def download(on_progress=None, cancelled=None):
    """Download the latest deno, check it against the release's SHA-256, and put deno.exe next to the app. Returns its
    version. on_progress(fraction) while downloading. If the old deno is running right then, the new one waits as
    deno.exe.new and is put in place the next time deno is needed."""
    with _get(DOWNLOAD + ASSET + ".sha256sum") as r:
        expected = expected_sha256(r.read().decode("utf-8", "replace"))
    if not expected:
        raise RuntimeError("Couldn't find the checksum of the deno release")
    dest = path()
    zip_tmp, exe_tmp = dest + ".zip.part", dest + ".part"
    try:
        h = hashlib.sha256()
        with _get(DOWNLOAD + ASSET, timeout=60) as r, open(zip_tmp, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            while True:
                if cancelled and cancelled():
                    raise RuntimeError("Cancelled")
                chunk = r.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if on_progress and total:
                    on_progress(got / total)
        if h.hexdigest() != expected:
            raise RuntimeError("The downloaded deno didn't match its checksum, so it wasn't used")
        try:
            with zipfile.ZipFile(zip_tmp) as z, z.open(FILE) as src, open(exe_tmp, "wb") as out:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
        except (KeyError, zipfile.BadZipFile):
            raise RuntimeError("The downloaded file isn't a deno release") from None
        version = version_of(exe_tmp)
        if not version:
            raise RuntimeError("The downloaded deno doesn't start on this computer")
        try:
            os.replace(exe_tmp, dest)
        except PermissionError:
            if not os.path.isfile(dest):
                raise
            os.replace(exe_tmp, pending_path())  # (the old one is running a check right now)
        return version
    finally:
        for p in (zip_tmp, exe_tmp):
            try:
                os.remove(p)
            except OSError:
                pass


def remove():
    """Delete deno.exe (and a waiting new one). Raises PermissionError while it's running."""
    for p in (pending_path(), path()):
        if os.path.isfile(p):
            os.remove(p)
