"""Puts QuickJS-ng's Windows build in build\\qjs.exe for build.bat (it goes inside the exe, like ffmpeg).

yt-dlp uses it to solve YouTube's JavaScript checks when YouTube holds a video's formats back and there's no deno
(engine.js_runtime). QuickJS-ng publishes no checksum list, so the version and its SHA-256 are pinned here: to move
to a newer release, change both.
"""

import hashlib
import os
import sys
import urllib.request

VERSION = "v0.18.0"
SHA256 = "ff03398d74ea6e6bd3a8e58058f7003225abcac229d7d57775b7aaae812a49c7"
URL = f"https://github.com/quickjs-ng/quickjs/releases/download/{VERSION}/qjs-windows-x86_64.exe"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    dest = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build", "qjs.exe")
    if os.path.isfile(dest) and sha256(dest) == SHA256:
        print("QuickJS-ng", VERSION, "already in build\\qjs.exe")
        return 0
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".part"
    req = urllib.request.Request(URL, headers={"User-Agent": "YouTubeDownloader-build"})
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        f.write(r.read())
    got = sha256(tmp)
    if got != SHA256:
        os.remove(tmp)
        print(f"QuickJS-ng download: SHA-256 {got}, expected {SHA256}")
        return 1
    os.replace(tmp, dest)
    print("QuickJS-ng", VERSION, "saved in build\\qjs.exe")
    return 0


if __name__ == "__main__":
    sys.exit(main())
