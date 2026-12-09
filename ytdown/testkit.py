"""Test helpers that also ship in the exe (for --selftest-ui): test media made with ffmpeg, a local web server
that can misbehave on purpose, made-up video info pointing at it (so the whole download path runs without
YouTube), a probe of finished files, and this process's child processes. tests/common.py re-exports all of it.
"""

import ctypes
import http.server
import json
import os
import re
import shutil
import socketserver
import subprocess
import threading
import time
from ctypes import wintypes

NO_WINDOW = 0x08000000


class Fail(Exception):
    pass


def need(cond, msg):
    if not cond:
        raise Fail(msg)


# ---- ffmpeg ---------------------------------------------------------------------------------------------------
def ffmpeg():
    from . import engine as E

    return E.find_ffmpeg()


def ff(*args, timeout=300):
    r = subprocess.run([ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", "-nostdin", *args],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                       creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise Fail(f"ffmpeg failed: {r.stderr.strip()[-400:]}  args={args}")


def probe(path):
    """What ffmpeg says about a file: {'duration', 'video', 'audio', 'subs', 'cover', 'chapters', 'tags', 'w', 'h'}."""
    need(os.path.isfile(path), f"missing file {path}")
    err = subprocess.run([ffmpeg(), "-hide_banner", "-nostdin", "-i", path], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", creationflags=NO_WINDOW).stderr
    out = {"duration": None, "video": [], "audio": [], "subs": [], "cover": False, "chapters": [], "tags": {},
           "w": None, "h": None, "raw": err}
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    if m:
        out["duration"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    section = ""  # where the line is: "global", "chapter", "audio" (a sound stream's), "other"
    for line in err.splitlines():
        s = line.strip()
        if s.startswith("Input #0"):
            section = "global"
            continue
        if s.startswith("Metadata:") or s.startswith("Duration:"):
            continue
        if s.startswith("Chapter"):
            section = "chapter"
        elif s.startswith("Stream #"):
            section = "audio" if ": Audio:" in s else "other"
        m = re.match(r"Chapter #\d+[:.]\d+: start ([\d.]+), end ([\d.]+)", s)
        if m:
            out["chapters"].append([float(m[1]), float(m[2]), ""])
            continue
        if section == "chapter" and re.match(r"title\s*:", s) and not out["chapters"][-1][2]:
            out["chapters"][-1][2] = s.split(":", 1)[1].strip()
            continue
        m = re.match(r"([\w-]+)\s*:\s?(.*)$", s)
        if m and section in ("global", "audio") and not s.startswith("Stream #"):
            out["tags"].setdefault(m[1].lower(), m[2])  # (Ogg keeps its tags on the sound stream)
        m = re.search(r"Stream #\S+.*?: (Video|Audio|Subtitle): (\w+)", s)
        if m:
            if m[1] == "Video" and "attached pic" in s:
                out["cover"] = True
                size = re.search(r", (\d{2,5})x(\d{2,5})", s)
                out["cover_size"] = (int(size[1]), int(size[2])) if size else None
            elif m[1] == "Video":
                out["video"].append(m[2])
                size = re.search(r", (\d{2,5})x(\d{2,5})", s)
                if size and out["w"] is None:
                    out["w"], out["h"] = int(size[1]), int(size[2])
            elif m[1] == "Audio":
                out["audio"].append(m[2])
            else:
                out["subs"].append(m[2])
    return out


# ---- test media -----------------------------------------------------------------------------------------------
LENGTH = 12.0  # seconds of every sample
CHAPTERS = [{"start_time": 0.0, "end_time": 4.0, "title": "Intro"},
            {"start_time": 4.0, "end_time": 8.0, "title": "Middle part"},
            {"start_time": 8.0, "end_time": LENGTH, "title": "End"}]
VTT = """WEBVTT

00:00:01.000 --> 00:00:03.000
Hello from the test

00:00:05.000 --> 00:00:07.500
Second line, ünïcödé ✓

00:00:09.000 --> 00:00:11.000
Last line
"""

SAMPLE_FILES = {
    # name: (ffmpeg args after the inputs, needs picture, needs sound)
    "v720.mp4": (["-map", "0:v", "-c:v", "libx264", "-preset", "ultrafast", "-g", "48", "-pix_fmt", "yuv420p",
                  "-movflags", "+faststart", "-s", "1280x720"], True, False),
    "v360.mp4": (["-map", "0:v", "-c:v", "libx264", "-preset", "ultrafast", "-g", "48", "-pix_fmt", "yuv420p",
                  "-movflags", "+faststart", "-s", "640x360"], True, False),
    "v720.webm": (["-map", "0:v", "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "400k",
                   "-g", "48", "-pix_fmt", "yuv420p", "-s", "1280x720"], True, False),
    "a.m4a": (["-map", "1:a", "-c:a", "aac", "-b:a", "128k"], False, True),
    "a.webm": (["-map", "1:a", "-c:a", "libopus", "-b:a", "96k"], False, True),
    "av360.mp4": (["-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "ultrafast", "-g", "48",
                   "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", "-s", "640x360"],
                  True, True),
    "silent360.mp4": (["-map", "0:v", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                       "-movflags", "+faststart", "-s", "640x360"], True, False),
}


def make_samples(folder):
    """The test media (made once, kept in folder). Returns folder."""
    os.makedirs(folder, exist_ok=True)
    src = ["-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=24:duration={LENGTH}",
           "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={LENGTH}"]
    for name, (args, _v, _a) in SAMPLE_FILES.items():
        path = os.path.join(folder, name)
        if not os.path.isfile(path) or os.path.getsize(path) < 1000:
            ff(*src, *args, "-t", str(LENGTH), path)
    for name, size in (("thumb.jpg", "1280x720"), ("thumb.webp", "1280x720"), ("tall.png", "360x640")):
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            ff("-f", "lavfi", "-i", f"testsrc2=size={size}:duration=1", "-frames:v", "1", path)
    with open(os.path.join(folder, "en.vtt"), "w", encoding="utf-8") as f:
        f.write(VTT)
    with open(os.path.join(folder, "ja.vtt"), "w", encoding="utf-8") as f:
        f.write(VTT.replace("Hello from the test", "テストです"))
    return folder


HLS_KEY = bytes(range(16)).hex()


def make_hls(folder, seconds=LENGTH):
    """An AES-128 HLS stream in folder/hls (index.m3u8, key.bin, segments). Returns the key as hex."""
    hls = os.path.join(folder, "hls")
    if os.path.isfile(os.path.join(hls, "index.m3u8")):
        return HLS_KEY
    os.makedirs(hls, exist_ok=True)
    with open(os.path.join(hls, "key.bin"), "wb") as f:
        f.write(bytes.fromhex(HLS_KEY))
    info = os.path.join(hls, "keyinfo.txt")
    with open(info, "w") as f:  # line 1: the key's URI in the playlist (relative), line 2: the key file
        f.write("key.bin\n" + os.path.join(hls, "key.bin") + "\n")
    ff("-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=24:duration={seconds}", "-f", "lavfi", "-i",
       f"sine=frequency=330:duration={seconds}", "-c:v", "libx264", "-preset", "ultrafast", "-g", "48",
       "-pix_fmt", "yuv420p", "-c:a", "aac", "-hls_time", "2", "-hls_playlist_type", "vod",
       "-hls_key_info_file", info, "-hls_segment_filename", os.path.join(hls, "seg%03d.ts"),
       os.path.join(hls, "index.m3u8"))
    os.remove(info)
    return HLS_KEY


# ---- a local web server that can misbehave ----------------------------------------------------------------------
class Faults:
    """How the server misbehaves, per file name: {name: mode}. Modes:
    'drop'      sends half the file, then closes the connection (every time)
    'drop1'     like drop, but only the first request
    '429' '403' '404' '500'   answers that status
    'slow'      sends the file in small pieces with pauses (slow connection)
    'wronglen'  says the file is bigger than it is
    'garbage'   sends random bytes instead of the file
    'empty'     an empty 200 answer
    'needref'   403 unless the request has a Referer
    """

    def __init__(self):
        self.modes = {}
        self.hits = {}
        self.lock = threading.Lock()

    def set(self, **modes):
        with self.lock:
            self.modes = {k.replace("__", "."): v for k, v in modes.items()}
            self.hits = {}

    def take(self, name):
        with self.lock:
            self.hits[name] = self.hits.get(name, 0) + 1
            mode = self.modes.get(name)
            if mode == "drop1" and self.hits[name] > 1:
                return None
            return mode


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_HEAD(self):
        self.do_GET(head=True)

    def do_GET(self, head=False):
        name = self.path.split("?")[0].lstrip("/")
        server = self.server
        mode = server.faults.take(name)
        path = os.path.join(server.folder, *name.split("/"))
        if mode == "needref" and not self.headers.get("Referer"):
            mode = "403"
        if mode in ("429", "403", "404", "500"):
            body = f"error {mode}".encode()
            self.send_response(int(mode))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head:
                self.wfile.write(body)
            return
        if not os.path.isfile(path):
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        with open(path, "rb") as f:
            data = f.read()
        if mode == "garbage":
            data = os.urandom(len(data))
        if mode == "empty":
            data = b""
        start, end, status = 0, len(data) - 1, 200
        rng = self.headers.get("Range")
        if rng and data:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m[1]:
                    start = int(m[1])
                    end = int(m[2]) if m[2] else len(data) - 1
                else:
                    start = max(0, len(data) - int(m[2]))
                end = min(end, len(data) - 1)
                if start >= len(data):
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{len(data)}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206
        part = data[start:end + 1]
        self.send_response(status)
        ctype = {"mp4": "video/mp4", "m4a": "audio/mp4", "webm": "video/webm", "vtt": "text/vtt",
                 "jpg": "image/jpeg", "png": "image/png", "webp": "image/webp",
                 "m3u8": "application/vnd.apple.mpegurl", "ts": "video/mp2t"}.get(name.rsplit(".", 1)[-1],
                                                                                  "application/octet-stream")
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        length = len(part) + (100000 if mode == "wronglen" else 0)
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
        if mode in ("drop", "drop1", "wronglen"):
            self.send_header("Connection", "close")
        self.end_headers()
        if head:
            return
        try:
            if mode in ("drop", "drop1"):
                self.wfile.write(part[:len(part) // 2])
                self.wfile.flush()
                self.close_connection = True
                return
            if mode == "slow":
                for k in range(0, len(part), 16384):
                    if server.faults.modes.get(name) != "slow":  # (switched off: the rest at full speed)
                        self.wfile.write(part[k:])
                        return
                    self.wfile.write(part[k:k + 16384])
                    self.wfile.flush()
                    time.sleep(0.05)
                return
            self.wfile.write(part)
            if mode == "wronglen":
                self.close_connection = True
        except (ConnectionError, OSError):
            pass


class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(folder):
    """(server, base url, faults) for a local server of folder, on a free port."""
    srv = _Server(("127.0.0.1", 0), _Handler)
    srv.folder, srv.faults = folder, Faults()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}", srv.faults


# ---- made-up video info (what yt-dlp would read from YouTube), pointing at the local server ----------------------
_counter = [0]


def fake_video(base, *, vid=None, title="Test video: \"quotes\" / slashes * and ünïcödé ✓", formats="youtube",
               chapters=True, subs=("en", "ja"), thumb="thumb.jpg", duration=LENGTH):
    """yt-dlp's info for a made-up YouTube video whose files are on the local server. Kept in the engine's read
    cache, so fetch() and download() use it without asking any site. Returns (url, raw)."""
    from . import engine as E

    _counter[0] += 1
    vid = vid or f"TST{_counter[0]:08d}"
    url = f"https://www.youtube.com/watch?v={vid}"

    def fmt(fid, name, ext, vcodec, acodec, w=None, h=None, tbr=None):
        return {"format_id": fid, "url": f"{base}/{name}", "ext": ext, "vcodec": vcodec, "acodec": acodec,
                "width": w, "height": h, "tbr": tbr, "protocol": "http", "filesize": None,
                "http_headers": {"User-Agent": "test"}}
    sets = {
        "youtube": [fmt("18", "av360.mp4", "mp4", "avc1.42001E", "mp4a.40.2", 640, 360, 500),
                    fmt("134", "v360.mp4", "mp4", "avc1.4d401e", "none", 640, 360, 300),
                    fmt("136", "v720.mp4", "mp4", "avc1.4d401f", "none", 1280, 720, 1200),
                    fmt("247", "v720.webm", "webm", "vp9", "none", 1280, 720, 900),
                    fmt("140", "a.m4a", "m4a", "none", "mp4a.40.2", tbr=128),
                    fmt("251", "a.webm", "webm", "none", "opus", tbr=96)],
        "h264only": [fmt("134", "v360.mp4", "mp4", "avc1.4d401e", "none", 640, 360, 300),
                     fmt("136", "v720.mp4", "mp4", "avc1.4d401f", "none", 1280, 720, 1200),
                     fmt("140", "a.m4a", "m4a", "none", "mp4a.40.2", tbr=128)],
        "combined": [fmt("18", "av360.mp4", "mp4", "avc1.42001E", "mp4a.40.2", 640, 360, 500)],
        "silent": [fmt("134", "silent360.mp4", "mp4", "avc1.4d401e", "none", 640, 360, 300)],
    }
    raw = {
        "id": vid, "title": title, "fulltitle": title, "duration": duration,
        "channel": "Test Channel", "uploader": "Test Channel", "uploader_id": "@testchannel",
        "channel_id": "UCtest", "uploader_url": "https://www.youtube.com/@testchannel",
        "webpage_url": url, "original_url": url, "webpage_url_basename": "watch", "extractor": "youtube",
        "extractor_key": "Youtube", "upload_date": "20261201", "description": "A made-up video for the tests.",
        "formats": sets[formats], "chapters": [dict(c) for c in CHAPTERS] if chapters else None,
        "subtitles": {lang: [{"ext": "vtt", "url": f"{base}/{lang}.vtt", "name": lang}] for lang in subs},
        "thumbnails": [{"url": f"{base}/{thumb}", "id": "0", "preference": 1}] if thumb else [],
        "thumbnail": f"{base}/{thumb}" if thumb else None,
        "live_status": "not_live", "playable_in_embed": True, "availability": "public",
        "_type": "video",
    }
    E._keep(url, raw, raw["webpage_url"])
    return url, raw


# ---- my child processes (ffmpeg left running?) ------------------------------------------------------------------
from .procs import descendants  # noqa: E402,F401


def wait_no_children(names=("ffmpeg.exe", "ffmpeg-win-x86_64-v9.0.2.exe"), timeout=10):
    names = tuple(n.lower() for n in names)
    end = time.time() + timeout
    while True:
        left = [p for p in descendants() if p[1].lower() in names or p[1].lower().startswith("ffmpeg")]
        if not left or time.time() > end:
            return left
        time.sleep(0.2)


def fresh(path):
    shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path, exist_ok=True)
    return path


def files_in(folder):
    """Every file and folder name in folder (hidden ones too), sorted."""
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return []


def dump(obj):
    return json.dumps(obj, ensure_ascii=False)
