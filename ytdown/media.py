"""Media access for the cut editor, all through the bundled ffmpeg (no extra dependencies).

- Source: what the editor needs about one video: duration, frame rate, a low-resolution video stream
  for frames and playback, a small audio stream, and YouTube's storyboard sprite sheets.
- FrameGrabber: one exact frame at a time, newest request wins (dragging asks for many).
- Storyboard: YouTube's preview sprite sheets: instant, low-resolution frames for the filmstrip.
- AudioTrack: downloads the small audio stream once (in 10 MB ranges, which YouTube serves at full
  speed), then builds a waveform envelope from it. Playback reads the same local file, so seeking is
  instant.
- Player: plays from any point with sound. Audio goes to Windows' waveOut; video frames are shown
  when the audio clock reaches them, so picture and sound stay in sync.
"""

import ctypes
import gc
import hashlib
import http.client
import io
import math
import os
import re
import queue
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from array import array
from collections import OrderedDict
from ctypes import wintypes

from PIL import Image

from . import engine as E

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
PEAKS_PER_SEC = 100  # waveform resolution: one peak every 10 ms
AUDIO_RATE = 48000  # what Windows mixes at (no resampling on the way)


def _ffmpeg():
    return E.find_ffmpeg() or "ffmpeg"


class _LRU:
    """A dict that keeps at most `limit` entries: the one used longest ago goes first (several threads use it)."""

    def __init__(self, limit):
        self.limit = limit
        self._d = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key, default=None):
        with self._lock:
            if key in self._d:
                self._d.move_to_end(key)
                return self._d[key]
        return default

    def __setitem__(self, key, value):
        with self._lock:
            self._d[key] = value
            self._d.move_to_end(key)
            while len(self._d) > self.limit:
                self._d.popitem(last=False)

    def __len__(self):
        return len(self._d)

    def clear(self):
        with self._lock:
            self._d.clear()


_COOKIE_ATTRS = {"domain", "path", "secure", "expires", "version", "max-age", "httponly", "samesite", "comment"}


def _cookie_pairs(text):
    """['a=1', 'b=2'] from yt-dlp's cookie text ('a=1; Domain=x; Path=/; b=2'): its attributes are left out."""
    out = []
    for part in (text or "").split(";"):
        name, eq, value = part.strip().partition("=")
        if eq and name and name.lower() not in _COOKIE_ATTRS:
            out.append(f"{name}={value}")
    return out


def with_cookies(headers, *formats):
    """headers plus a Cookie header: what yt-dlp kept for these formats (format["cookies"], which it scopes to the
    format's link) and any Cookie header already there. Sites like TikTok answer 403 to a media link without them."""
    headers = dict(headers or {})
    pairs = []
    for key in [k for k in headers if k.lower() == "cookie"]:
        pairs += _cookie_pairs(headers.pop(key))
    for f in formats:
        if f:
            pairs += _cookie_pairs(f.get("cookies"))
            pairs += _cookie_pairs((f.get("http_headers") or {}).get("Cookie"))
    seen, kept = set(), []
    for p in pairs:
        if p.split("=", 1)[0] not in seen:
            seen.add(p.split("=", 1)[0])
            kept.append(p)
    if kept:
        headers["Cookie"] = "; ".join(kept)
    return headers


def _retry_after(ex):
    """Seconds a server asks to wait (Retry-After), or None."""
    try:
        return max(0.0, float(ex.headers.get("Retry-After")))
    except (AttributeError, TypeError, ValueError):
        return None


class RangeProxy:
    """Local HTTP server that ffmpeg reads YouTube streams through.

    ffmpeg asks for open-ended ranges ("bytes=4644076-"), which YouTube throttles to about playback speed, so a
    seek could take seconds before the first frame. The proxy asks YouTube for bounded chunks instead (served at
    full speed) and passes them on as one response.
    """

    GIVE_UP = 30  # seconds without a single byte before a stream counts as lost
    MAX_WAIT = 10  # longest "try again in N seconds" (Retry-After) that is waited for

    _server = None
    _lock = threading.Lock()
    _streams = {}  # key -> [url, headers, size, relink, owners (ids of the Sources using it)]

    @classmethod
    def url_for(cls, url, headers, relink=None, owner=None):
        """A 127.0.0.1 URL serving `url`, or None when the proxy can't run. owner (a Source) says who uses it:
        forget(owner) lets go of it when its window closes."""
        with cls._lock:
            if cls._server is None:
                try:
                    cls._server = cls._start()
                except OSError:
                    cls._server = False
            if not cls._server:
                return None
            key = hashlib.sha1(url.encode("utf-8", "replace")).hexdigest()[:20]
            entry = cls._streams.get(key)
            if entry is None:
                entry = cls._streams[key] = [url, dict(headers or {}), None, relink, set()]
            elif relink:  # the newest Cut window's source (an earlier one may be closed)
                entry[3] = relink
            entry[4].add(id(owner) if owner is not None else 0)
            return f"http://127.0.0.1:{cls._server.server_address[1]}/{key}"

    @classmethod
    def forget(cls, owner):
        """A Source is done: its streams (and the relink function that keeps the Source alive) are dropped, unless
        another window still uses them."""
        with cls._lock:
            for key in list(cls._streams):
                owners = cls._streams[key][4]
                owners.discard(id(owner))
                if not owners:
                    del cls._streams[key]

    @classmethod
    def _start(cls):
        import http.client
        import http.server

        streams = cls._streams

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_HEAD(self):
                self._serve(body=False)

            def do_GET(self):
                self._serve(body=True)

            def _gone(self):
                """True when the client (ffmpeg) has hung up."""
                try:
                    ready, _, _ = select.select([self.connection], [], [], 0)
                    return bool(ready) and self.connection.recv(1, socket.MSG_PEEK) == b""
                except (OSError, ValueError):
                    return True

            def _nap(self, seconds):
                """Wait; False when the client hung up meanwhile (nobody is waiting for the answer any more)."""
                end = time.monotonic() + seconds
                while True:
                    if self._gone():
                        return False
                    left = end - time.monotonic()
                    if left <= 0:
                        return True
                    time.sleep(min(0.1, left))

            @staticmethod
            def _backoff(ex, fails):
                """Seconds to wait before asking again, None when asking again would not help: a server that says
                "slow down" (429) is believed, not asked again every half second."""
                if getattr(ex, "code", 0) == 429:
                    after = _retry_after(ex)
                    return None if after is None or after > cls.MAX_WAIT or fails >= 3 else max(1.0, after)
                return min(0.5 * 2 ** fails, 8.0)

            def _refuse(self):
                try:
                    self.send_error(502)
                except OSError:
                    pass

            def _serve(self, body):
                entry = streams.get(self.path.lstrip("/"))
                if entry is None:
                    self.send_error(404)
                    return
                url, headers, size, relink = entry[:4]
                relinks = 0

                def refused(ex):
                    """YouTube refused the link: True when there's a working one now (entry updated)."""
                    nonlocal url, headers, relinks
                    if getattr(ex, "code", 0) not in (403, 410) or not relink or relinks >= 3:
                        return False
                    relinks += 1
                    new = relink(url)
                    if not new:
                        return False
                    url, headers = new
                    entry[0], entry[1] = url, headers
                    return True

                deadline = time.monotonic() + cls.GIVE_UP
                fails = 0
                while size is None:
                    try:
                        size = entry[2] = cls._size(url, headers)
                    except Exception as ex:
                        if refused(ex):
                            deadline = time.monotonic() + cls.GIVE_UP
                            continue
                        wait = self._backoff(ex, fails)
                        fails += 1
                        if (getattr(ex, "code", 0) in (403, 404, 410) or isinstance(ex, _NoSize) or wait is None
                                or time.monotonic() > deadline):
                            self._refuse()
                            return
                        if not self._nap(wait):
                            return
                start, end, partial = 0, size - 1, False
                rng = self.headers.get("Range", "")
                if rng.startswith("bytes="):
                    a, _, b = rng[6:].split(",")[0].partition("-")
                    if a.strip():
                        start = int(a)
                        if b.strip():
                            end = min(end, int(b))
                    elif b.strip():  # last N bytes
                        start = max(0, size - int(b))
                    partial = True
                if start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.end_headers()
                    return
                self.send_response(206 if partial else 200)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(end - start + 1))
                if partial:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.end_headers()
                if not body:
                    return
                pos, chunk = start, 256 * 1024  # small first chunk: the first frame comes quickly
                failing_since = None
                fails = 0
                wait = 0.5
                while pos <= end:
                    before = pos
                    last = min(end, pos + chunk - 1)
                    fatal = False
                    wait = min(0.5 * 2 ** fails, 8.0)
                    try:
                        req = urllib.request.Request(url, headers={**headers, "Range": f"bytes={pos}-{last}"})
                        with urllib.request.urlopen(req, timeout=15) as r:
                            if r.status != 206 and pos > 0:
                                raise OSError("range ignored")
                            while pos <= last:
                                piece = r.read(min(64 * 1024, last - pos + 1))
                                if not piece:
                                    break  # cut short: ask again from here
                                try:
                                    self.wfile.write(piece)
                                except OSError:
                                    return  # ffmpeg hung up (it seeked or was stopped)
                                pos += len(piece)
                    except urllib.error.HTTPError as ex:
                        if refused(ex):
                            failing_since = None
                            continue
                        fatal = ex.code in (403, 404, 410)  # the link expired: retrying won't help
                        if not fatal:
                            asked = self._backoff(ex, fails)
                            if asked is None:  # "slow down" for longer than is worth waiting: give up
                                fatal = True
                            else:
                                wait = asked
                    except (OSError, http.client.HTTPException):
                        pass  # connection to YouTube lost: retry from pos
                    if pos > before:
                        failing_since = None
                        fails = 0
                        if pos > last:
                            chunk = min(chunk * 2, 4 * 1024 * 1024)
                        continue
                    failing_since = failing_since or time.monotonic()
                    if fatal or time.monotonic() - failing_since > cls.GIVE_UP:
                        return
                    fails += 1
                    if not self._nap(wait):  # (and nothing more is asked once ffmpeg has hung up)
                        return

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        server.handle_error = lambda request, address: None  # a player closing its connection mid-read is normal
        threading.Thread(target=server.serve_forever, daemon=True, name="range-proxy").start()
        return server

    @staticmethod
    def _size(url, headers):
        req = urllib.request.Request(url, headers={**headers, "Range": "bytes=0-0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            cr = r.headers.get("Content-Range", "")
            if "/" in cr and cr.rsplit("/", 1)[1].strip().isdigit():
                return int(cr.rsplit("/", 1)[1])
            length = r.headers.get("Content-Length")
            if length and r.status == 200:
                return int(length)
        raise _NoSize("unknown size")


class _NoSize(RuntimeError):
    """The server doesn't say how big the file is (asking again gives the same answer)."""


def _stream(url, headers, src=None):
    """(ffmpeg input args, url to pass to -i): through the range proxy for web streams.
    With src, a link YouTube refuses is replaced (see Source.relink)."""
    if not url.startswith("http"):
        return [], url
    local = None
    if src is None or not src.closed:  # (a closed window's leftover thread doesn't put the stream back)
        local = RangeProxy.url_for(url, headers, src.relink if src is not None else None, src)
    if local:
        return [], local
    args = ["-headers", "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items())] if headers else []
    return args, url


def _env():
    """ffmpeg's environment: the app's own relay on 127.0.0.1 must not go through a proxy set by http_proxy."""
    env = dict(os.environ)
    old = ""
    for k in [k for k in env if k.lower() == "no_proxy"]:
        old = env.pop(k)
    env["no_proxy"] = ",".join(x for x in (old, "127.0.0.1", "localhost") if x)
    return env


def _run(args, **kw):
    return subprocess.Popen([_ffmpeg(), "-nostdin", "-hide_banner", "-loglevel", "error", *args],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                            creationflags=NO_WINDOW, env=_env(), **kw)


class _BadAnswer(OSError):
    """A server's answer that doesn't add up (asking again gives the same)."""


def fetch_to_file(url, headers, path, total=None, on_progress=None, alive=lambda: True, chunk=10 * 1024 * 1024,
                  relink=None, limit=None):
    """Download url to path in byte ranges (YouTube serves ranged requests at full speed). Returns the bytes saved.
    Raises OSError when the answers don't add up (the file cut short, a wrong part, more than `limit` bytes: 512 MB
    unless told). The file is deleted again unless the whole file came (or alive() said stop).
    relink(url) -> (url, headers) or None: a working link when YouTube refuses this one."""
    limit = limit or MAX_FETCH
    got = relinks = 0
    sure = None  # the file's size as the server says it (Content-Range), which beats the caller's estimate
    ok = False
    try:
        with open(path, "wb") as f:
            while alive():
                req = urllib.request.Request(url, headers={**(headers or {}),
                                                           "Range": f"bytes={got}-{got + chunk - 1}"})
                try:
                    with urllib.request.urlopen(req, timeout=30) as r:
                        if r.status != 206:  # the server ignored the range: what comes is the whole file, once
                            f.seek(0)
                            f.truncate()
                            got = 0
                            size = total or int(r.headers.get("Content-Length") or 0) or None
                            while alive():
                                piece = r.read(1024 * 1024)
                                if not piece:
                                    ok = True
                                    break
                                got += len(piece)
                                if got > limit:
                                    raise _BadAnswer("The file is bigger than a preview needs")
                                f.write(piece)
                                if size and on_progress:
                                    on_progress(min(0.99, got / size))
                            break
                        m = re.match(r"bytes (\d+)-\d+/(\d+|\*)", r.headers.get("Content-Range", ""))
                        if m and int(m.group(1)) != got:
                            raise _BadAnswer("The server sent another part of the file than asked for")
                        if m and m.group(2) != "*":
                            sure = total = int(m.group(2))
                        data = r.read()
                except urllib.error.HTTPError as ex:
                    if ex.code == 416:  # asked past the end: finished
                        ok = True
                        break
                    if ex.code in (403, 410) and relink and relinks < 3:
                        relinks += 1
                        new = relink(url)
                        if new:
                            url, headers = new
                            continue
                    raise
                if not alive():
                    break
                if not data:
                    if sure and got < sure:
                        raise _BadAnswer("The download stopped before the end of the file")
                    ok = True
                    break
                if got + len(data) > limit:
                    raise _BadAnswer("The file is bigger than a preview needs")
                f.write(data)
                got += len(data)
                if total and on_progress:
                    on_progress(min(0.99, got / total))
                if total and got >= total:
                    ok = True
                    break
                if len(data) < chunk and not sure:  # (with a size from the server, a short answer is asked on)
                    ok = True
                    break
    finally:
        if not ok:  # (the caller's own finally has nothing left to delete)
            try:
                os.remove(path)
            except OSError:
                pass
    return got


MAX_FETCH = 512 * 1024 * 1024  # bytes: fetch_to_file's cap when it doesn't know better
_TEMP_PREFIX = "ytdl-preview-"
_mine = set()  # temp files this run made


def temp_path(suffix):
    fd, path = tempfile.mkstemp(prefix=_TEMP_PREFIX, suffix=suffix)
    os.close(fd)
    _mine.add(path)
    return path


def remove_now(path, tries=10):
    """Delete a temp file, asking again for a couple of seconds while something (ffmpeg closing) still holds it."""
    for _ in range(tries):
        try:
            os.remove(path)
        except FileNotFoundError:
            break
        except OSError:
            time.sleep(0.2)
            gc.collect()  # (a file left open by a failed download is closed once its error is cleaned up)
            continue
        break
    if not os.path.exists(path):
        _mine.discard(path)


def remove_later(path):
    """Delete a temp file once nothing holds it any more (ffmpeg or a download may still be closing it)."""
    threading.Thread(target=remove_now, args=(path, 150), daemon=True).start()


# ---- source ------------------------------------------------------------------------------------
class Source:
    def __init__(self, duration, fps, video, audio, headers=None, width=16, height=9, storyboard=None,
                 audio_size=None, title="", video_size=None, video_end=None):
        self.duration, self.fps = float(duration or 0), float(fps or 30)
        self.video_end = video_end or self.duration  # the picture may end a little before the sound
        self.video, self.audio, self.headers = video, audio, headers or {}
        self.width, self.height = width or 16, height or 9
        self.storyboard = storyboard
        self.audio_size = audio_size
        self.video_size = video_size
        self.title = title
        self.page = None  # the video's YouTube link, to read fresh stream links if these stop working
        self.audio_lang = None  # the sound track chosen on the card (None: the video's own)
        self.available_at = 0  # YouTube serves only the start of the streams until then (the time of its ad)
        self.closed = False
        self._relink_lock = threading.Lock()
        self._relinked = -1e9
        self._old = {}  # earlier links -> "video" / "audio"

    def close(self):
        """The Cut window closed: let go of the relay's entry for these streams (and the sheets loaded for them)."""
        self.closed = True
        RangeProxy.forget(self)
        if self.storyboard is not None:
            self.storyboard.cache.clear()

    def relink(self, url):
        """YouTube refused url: (a working link, headers) for the same stream, or None. Before available_at,
        that's waiting for it; after, it's reading the video again for fresh links (at most every 20 s)."""
        wait = self.available_at - time.time()
        if wait > 0:
            time.sleep(min(wait, 120) + 0.5)
            return url, self.headers
        with self._relink_lock:
            kind = "video" if url == self.video else "audio" if url == self.audio else self._old.get(url)
            if kind is None:
                return None
            current = getattr(self, kind)
            if current != url:  # already replaced
                return current, self.headers
            if not self.page or time.monotonic() - self._relinked < 20:
                return None
            self._relinked = time.monotonic()
            try:
                E.forget_read(self.page)
                new = fetch_source(self.page, audio_lang=self.audio_lang)
            except Exception:
                return None
            if not new.video:
                return None
            for k in ("video", "audio"):
                if getattr(self, k):
                    self._old[getattr(self, k)] = k
            self.video, self.headers, self.available_at = new.video, new.headers, new.available_at
            if new.audio:
                self.audio = new.audio
            wait = self.available_at - time.time()
        if wait > 0:  # the fresh links have their own wait
            time.sleep(min(wait, 120) + 0.5)
        return getattr(self, kind), self.headers

    @property
    def aspect(self):
        return self.width / self.height if self.height else 16 / 9

    def snap(self, t):
        """Nearest frame time."""
        return max(0.0, min(self.duration, round(t * self.fps) / self.fps))


def stream_length(f, reported):
    """Exact length of a stream (YouTube puts it in the link), or None. The reported one is in whole seconds."""
    m = re.search(r"[?&/]dur[=/]([0-9]+[.][0-9]+)", (f or {}).get("url") or "")
    length = float(m.group(1)) if m else 0
    return length if length > 0 and (not reported or abs(length - reported) <= 3) else None


def _pick_audio(audios, lang=None):
    """The sound track for the preview: in the card's language when it has one (Settings.audio_lang), else the
    video's own (highest language_preference: YouTube marks the original so), then the smallest (quickest to load)."""
    if lang:
        same = [f for f in audios if (f.get("language") or "").lower() == lang.lower()]
        same = same or [f for f in audios if (f.get("language") or "").lower().split("-")[0] == lang.lower().split("-")[0]]
        audios = same or audios
    best = max(f.get("language_preference") or 0 for f in audios)
    audios = [f for f in audios if (f.get("language_preference") or 0) == best]
    return min(audios, key=lambda f: f.get("abr") or f.get("tbr") or 999)


def fetch_source(url, cancelled=None, audio_lang=None):
    """Read a YouTube video's streams. Raises on failure (message via engine.clean_error).
    cancelled(): True once nobody wants the answer (the window closed); audio_lang: the card's sound track."""
    info = E.read_raw(url)
    formats = info.get("formats") or []
    headers = info.get("http_headers") or {}
    duration = info.get("duration") or 0

    def https(f):
        return f.get("protocol") in ("https", "http") and f.get("url")

    # (X doesn't say what its single-file videos hold, and its GIFs not even their size: unknown is taken too)
    videos = [f for f in formats if https(f) and f.get("vcodec") != "none"
              and (f.get("height") or (f.get("vcodec") is None and f.get("acodec") != "none" and
                                       not (f.get("format_note") or "").lower().startswith("audio")))]

    # Low resolution is plenty for a preview and keeps seeking fast; prefer H.264 (cheap to decode).
    def vkey(f):
        h = E.short_side(f) or 0  # (an upright reel's 360x640 is the 360p one)
        return (abs(h - 360) if 0 < h <= 480 else 1000 + h, 0 if (f.get("vcodec") or "").startswith("avc") else 1)
    video = min(videos, key=vkey) if videos else None
    if video is None:  # only streamed in pieces (HLS) or otherwise unreadable here: a small copy is downloaded
        return downloaded_source(url, info, cancelled)
    audios = [f for f in formats if https(f) and f.get("acodec") not in (None, "none")
              and f.get("vcodec") in (None, "none")]
    audio = _pick_audio(audios, audio_lang) if audios else None
    width, height = video.get("width"), video.get("height")
    same_host = audio is not None and urllib.parse.urlparse(audio["url"]).hostname == \
        urllib.parse.urlparse(video["url"]).hostname
    vheaders = with_cookies(video.get("http_headers") or headers, video, audio if same_host else None)
    if not duration or not height or (audio is None and video.get("acodec") is None):
        p = probe_stream(video["url"], vheaders)  # ask the file: Instagram gives no length, X GIFs no size or sound
        duration = duration or p["duration"]
        width, height = width or p["width"], height or p["height"]
        if audio is None and video.get("acodec") is None and p["audio"]:
            # X: each file holds the sound too; the smallest one loads the waveform fastest
            audio = min((f for f in videos if f.get("acodec") is None), key=lambda f: f.get("tbr") or 1e9)
        if not duration:
            raise RuntimeError("Couldn't find out how long this video is.")
    if audio is None and video.get("acodec") not in (None, "none"):
        audio = video
    fps = video.get("fps") or 30
    sb = None
    boards = [f for f in formats if (f.get("format_id") or "").startswith("sb") and f.get("fragments")]
    if boards:
        best = max(boards, key=lambda f: (f.get("width") or 0) * (f.get("height") or 0))
        sb = Storyboard(best, headers, duration)
    video_end = stream_length(video, duration)
    duration = max(video_end or 0, stream_length(audio, duration) or 0) if video_end else duration

    def size_of(f):
        if not f or f.get("filesize"):
            return (f or {}).get("filesize")
        if f.get("vcodec") is None and f.get("acodec") is None:  # X: its estimates run several times too big
            try:
                return RangeProxy._size(f["url"], with_cookies(f.get("http_headers") or headers, f))
            except Exception:
                return None
        return f.get("filesize_approx")
    src = Source(duration, fps, video["url"], audio["url"] if audio else None,
                 dict(vheaders), width or 16, height or 9,
                 sb, size_of(audio), info.get("title") or "", size_of(video), video_end)
    src.page = url
    src.audio_lang = audio_lang
    src.available_at = max([f.get("available_at") or 0 for f in (video, audio) if f] or [0])
    return src


def probe_stream(url, headers=None):
    """What ffmpeg reads in a stream's header: {duration (s, 0 if unknown), width, height, audio (bool)}."""
    args = [_ffmpeg(), "-hide_banner", "-nostdin"]
    if headers:
        args += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in headers.items())]
    try:
        err = subprocess.run(args + ["-i", url], capture_output=True, text=True, errors="replace",
                             creationflags=NO_WINDOW, timeout=30).stderr
    except subprocess.TimeoutExpired:
        err = ""
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    v = re.search(r"Stream #.*Video: .*?, (\d{2,5})x(\d{2,5})", err)
    return {"duration": int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0,
            "width": int(v.group(1)) if v else None, "height": int(v.group(2)) if v else None,
            "audio": bool(re.search(r"Stream #.*Audio:", err))}


PREVIEW_DIR = os.path.join(tempfile.gettempdir(), "YouTubeDownloader-preview")
PREVIEW_COPY_MAX = 20 * 60  # seconds: longer videos aren't downloaded just for a preview
PREVIEW_COPY_BYTES = 400 * 1024 * 1024  # and a copy that grows past this (per stream) is stopped
_copy_locks = {}  # preview key -> Lock: one download per link at a time
_copy_locks_lock = threading.Lock()


class _CopyStopped(Exception):
    """Raised inside yt-dlp's progress hook to end a preview copy nobody waits for."""


def _preview_key(url):
    """The file name stem of a link's preview copy (a hash of the whole link: names can't be mixed up)."""
    return hashlib.sha1(E._read_key(url).encode("utf-8", "replace")).hexdigest()[:24]


def _preview_files(key=None):
    """(name, path) of the files in the preview folder, those of one key if given."""
    try:
        names = os.listdir(PREVIEW_DIR)
    except OSError:
        return []
    return [(n, os.path.join(PREVIEW_DIR, n)) for n in names if key is None or n.startswith(key + ".")]


def _is_copy_name(name, key):
    """key.mp4 / key.flv / key.f4v: a finished copy. Not yt-dlp's pieces (key.f137.mp4), its .part files or ours."""
    rest = name[len(key):]
    return name.startswith(key) and re.fullmatch(r"\.[A-Za-z0-9]{1,5}", rest) is not None \
        and rest[1:].lower() not in ("part", "ytdl", "temp")


def _remove_quietly(path):
    try:
        os.remove(path)
        return True
    except OSError:
        return False


def sweep_temp(final=False):
    """Delete what earlier runs left in %TEMP%: ytdl-preview-* files and unfinished preview copies nobody has touched
    for 15 minutes, and preview copies older than a day. Safe to call at start and at exit (it never raises, and files
    a second copy of the app is still writing are too fresh to go). With final=True (at exit) the temp files this run
    made go too. Returns how many files were deleted."""
    removed = 0
    now = time.time()
    try:
        if final:
            for p in list(_mine):
                removed += _remove_quietly(p)
                if not os.path.exists(p):
                    _mine.discard(p)
        tmp = tempfile.gettempdir()
        for name in os.listdir(tmp):
            if name.startswith(_TEMP_PREFIX):
                p = os.path.join(tmp, name)
                try:
                    if p in _mine and not final:
                        continue
                    if now - os.path.getmtime(p) > 900:
                        removed += _remove_quietly(p)
                except OSError:
                    pass
        for name, p in _preview_files():
            try:
                age = now - os.path.getmtime(p)
            except OSError:
                continue
            finished = re.fullmatch(r"[0-9a-f]{24}\.[A-Za-z0-9]{1,5}", name) is not None
            if age > 86400 or (not finished and age > 900):
                removed += _remove_quietly(p)
    except Exception:
        pass
    return removed


def forget_preview_copies(urls):
    """Delete the preview copies (and unfinished ones) of these links: a private window that closes leaves nothing
    of what was watched. Returns how many files were deleted."""
    removed = 0
    for url in urls or []:
        try:
            key = _preview_key(url)
        except Exception:
            continue
        for _name, p in _preview_files(key):
            removed += _remove_quietly(p)
    return removed


def _copy_ok(path, duration):
    """A copy is the right one when its length matches the video's (a copy made from pieces repeated by two downloads
    at once is longer)."""
    length = probe_stream(path)["duration"]
    return length > 0 and abs(length - duration) <= max(3.0, duration * 0.08)


def pieces_length(info):
    """How long a video that's streamed in pieces is, read from its own list of pieces (0 if it doesn't say: a
    live stream's list has no end). The smallest pictures are asked first; two tries at most."""
    headers = info.get("http_headers") or {}
    lists = [f for f in info.get("formats") or [] if (f.get("protocol") or "").startswith("m3u8") and f.get("url")
             and f.get("vcodec") != "none"]
    for f in sorted(lists, key=lambda f: f.get("height") or f.get("tbr") or 0)[:2]:
        found = probe_stream(f["url"], with_cookies(f.get("http_headers") or headers, f))["duration"]
        if found > 0:
            return found
    return 0


def downloaded_source(url, info, cancelled=None):
    """For videos without a stream the preview can read directly (only HLS pieces): a small copy (up to 480p) is
    downloaded and previewed. Kept for a day, so opening the cutter again is instant. One download per link at a
    time (a second window waits for it); cancelled() ends the download when the window that wanted it closed."""
    formats = info.get("formats") or []
    if formats and all(f.get("vcodec") == "none" or (f.get("format_note") or "").lower().startswith("audio")
                       for f in formats):
        raise RuntimeError("This post has only sound, no picture, so there's nothing to preview.")
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        raise RuntimeError("No preview: this is a live stream (it has no end to copy), so it can't be cut here.")
    duration = info.get("duration") or 0
    if duration <= 0:  # the page didn't say: the list of pieces does (their lengths added up)
        duration = pieces_length(info)
        if duration > 0:
            info = dict(info, duration=duration)
    if duration <= 0:
        raise RuntimeError("No preview: the length of this video isn't known, so it can't be copied for a preview.")
    if duration > PREVIEW_COPY_MAX:
        raise RuntimeError("No preview: this video is only streamed in pieces, and too long to copy for a preview.")
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    sweep_temp()
    key = _preview_key(url)
    with _copy_locks_lock:
        lock = _copy_locks.setdefault(key, threading.Lock())
    while not lock.acquire(timeout=0.3):  # another window is making this copy: wait for it, then use it
        if cancelled and cancelled():
            raise RuntimeError("Cancelled")
    try:
        done = [p for n, p in _preview_files(key) if _is_copy_name(n, key)]
        if done and not _copy_ok(done[0], duration):  # not the video (a leftover of something that went wrong)
            for p in done:
                _remove_quietly(p)
            done = []
        if not done:
            done = [_make_copy(url, info, key, duration, cancelled)]
    finally:
        lock.release()
    if probe_stream(done[0])["height"] is None:
        raise RuntimeError("This post has only sound, no picture, so there's nothing to preview.")
    src = local_source(done[0])
    src.title = info.get("title") or src.title
    if src.duration <= 0:
        raise RuntimeError("Couldn't find out how long this video is.")
    return src


def _make_copy(url, info, key, duration, cancelled):
    """Download the copy under a name of its own, check it, and only then give it its final name (so nobody ever
    reads, or reuses, a half-made file). Whatever is left of the attempt is deleted."""
    tag = f"{key}.t{os.urandom(4).hex()}"

    def hook(d):
        if cancelled and cancelled():
            raise _CopyStopped()
        if (d.get("downloaded_bytes") or 0) > PREVIEW_COPY_BYTES:
            raise _CopyStopped()

    opts = dict(E.base_options(), outtmpl=os.path.join(PREVIEW_DIR, tag + ".%(ext)s"), noplaylist=True,
                format="b[height<=480]/bv*[height<=480]+ba/wv*+ba/w/b", merge_output_format="mp4",
                progress_hooks=[hook])
    opts.update(E._stream_ydl_options(url))  # (a stream link's key and Referer)
    try:
        try:
            with E.new_ydl(opts) as ydl:
                ydl.process_ie_result(dict(info), download=True)
        except Exception as ex:
            if cancelled and cancelled():
                raise RuntimeError("Cancelled") from None
            if isinstance(ex, _CopyStopped) or "_CopyStopped" in repr(getattr(ex, "exc_info", "")):
                raise RuntimeError("No preview: the copy is getting too big for a preview.") from None
            raise RuntimeError(f"No preview: {E.clean_error(ex)}") from None
        made = [(n, p) for n, p in _preview_files(tag)
                if re.fullmatch(r"\.[A-Za-z0-9]{1,5}", n[len(tag):]) and n[len(tag) + 1:].lower() not in ("part", "ytdl")]
        if not made:
            raise RuntimeError("No preview stream is available for this video.")
        name, path = made[0]
        if not _copy_ok(path, duration):
            raise RuntimeError("No preview: the copy that was made isn't as long as the video. Try again.")
        for n, p in _preview_files(key):  # (an older copy of another type)
            if _is_copy_name(n, key):
                _remove_quietly(p)
        final = os.path.join(PREVIEW_DIR, key + name[len(tag):])
        try:
            os.replace(path, final)
        except OSError:
            raise RuntimeError("No preview: the preview copy is in use. Close the other Cut window and try again.") \
                from None
        return final
    finally:
        for _n, p in _preview_files(tag):
            if not _remove_quietly(p):  # (yt-dlp may still hold it until the error has gone by)
                remove_later(p)


def local_source(path):
    """Source for a local file (tests, and videos that are already downloaded)."""
    proc = subprocess.run([_ffmpeg(), "-hide_banner", "-i", path], capture_output=True, text=True,
                          errors="replace", creationflags=NO_WINDOW)
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", proc.stderr)
    duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0
    v = re.search(r"Video: .*?, (\d{2,5})x(\d{2,5}).*?, ([\d.]+) fps", proc.stderr)
    w, h, fps = (int(v.group(1)), int(v.group(2)), float(v.group(3))) if v else (16, 9, 30)
    return Source(duration, fps, path, path if "Audio:" in proc.stderr else None, None, w, h, None,
                  os.path.getsize(path), os.path.basename(path))


# ---- single frames ---------------------------------------------------------------------------------
def grab_frame(src, t, size, keyframe=False, timeout=20):
    """One frame at time t (exact unless keyframe=True), fitted into size=(w, h). PIL image or None.
    From the end of the picture on, it's the last frame."""
    t = max(0.0, min(t, src.video_end - 1 / src.fps))
    img, ended = _grab(src, t, size, keyframe, timeout)
    if ended and not keyframe and t > src.video_end - 3:  # the picture ends earlier than it says
        for back in (0.3, 1, 2, 4):
            img, ended = _grab(src, max(0.0, t - back), size, False, timeout)
            if not ended:
                break
    return img


def _grab(src, t, size, keyframe, timeout):
    """(image or None, whether there is no picture at t or later)"""
    w, h = size
    if not keyframe:
        t = max(0.0, t - 0.25 / src.fps)  # ffmpeg returns the first frame at or after t
    args = []
    if keyframe:
        args += ["-skip_frame", "nokey"]
    pre, url = _stream(src.video, src.headers, src)
    timeout += max(0.0, src.available_at - time.time())  # the proxy waits that long if YouTube refuses before
    args += [*pre, "-ss", f"{t:.4f}", "-i", url, "-frames:v", "1", "-an",
             "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease", "-c:v", "bmp", "-f", "image2pipe",
             "pipe:1"]
    proc = _run(args)
    try:
        data, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        return None, False
    if not data:
        return None, True
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
        return img.convert("RGB"), False
    except Exception:
        return None, False


class FrameGrabber:
    """Background exact-frame loader. request() replaces any waiting request (dragging sends many)."""

    def __init__(self, src, call_soon):
        self.src, self.call_soon = src, call_soon
        self.cv = threading.Condition()
        self.want = None
        self.alive = True
        self.busy = False
        threading.Thread(target=self._work, daemon=True, name="frames").start()

    def request(self, t, size, callback):
        with self.cv:
            self.want = (t, size, callback)
            self.cv.notify()

    def _work(self):
        while True:
            with self.cv:
                while self.alive and self.want is None:
                    self.cv.wait()
                if not self.alive:
                    return
                t, size, cb = self.want
                self.want = None
                self.busy = True
            try:
                img = grab_frame(self.src, t, size)
            except Exception:  # (ffmpeg couldn't be started...): the window says so, and the next request tries again
                img = None
            with self.cv:
                self.busy = False
                stale = self.want is not None
            if not stale and self.alive:
                self.call_soon(cb, t, img)

    def close(self):
        with self.cv:
            self.alive = False
            self.cv.notify()


# ---- storyboard / filmstrip tiles ---------------------------------------------------------------
class Storyboard:
    """YouTube's preview sprite sheets: a grid of small frames per image, one frame every few seconds."""

    def __init__(self, fmt, headers, duration):
        self.cols, self.rows = fmt.get("columns") or 1, fmt.get("rows") or 1
        self.tile = (fmt.get("width") or 160, fmt.get("height") or 90)
        self.headers = headers
        self.sheets = []  # (start, duration, url)
        start = 0.0
        for frag in fmt["fragments"]:
            d = frag.get("duration") or (duration / max(1, len(fmt["fragments"])))
            self.sheets.append((start, d, frag["url"]))
            start += d
        self.cache = _LRU(12)  # sheets are ~1.5 MB each: an hour-long video has about 40
        n = self.cols * self.rows
        fps = fmt.get("fps")
        self.per = 1 / fps if fps else self.sheets[0][1] / n  # seconds per picture
        # the last sheet is only as big as its pictures need
        self.last = max(1, min(n, round(duration * fps) - n * (len(self.sheets) - 1))) if fps and duration else n

    def locate(self, t):
        """(sheet index, tile index) for time t."""
        for i, (start, d, _url) in enumerate(self.sheets):
            if t < start + d or i == len(self.sheets) - 1:
                k = int(max(0.0, t - start) / self.per) if self.per > 0 else 0
                return i, min(k, (self.last if i == len(self.sheets) - 1 else self.cols * self.rows) - 1)
        return 0, 0

    def sheet(self, i):
        img = self.cache.get(i)
        if img is None:
            req = urllib.request.Request(self.sheets[i][2], headers={"User-Agent": self.headers.get(
                "User-Agent", "Mozilla/5.0")})
            with urllib.request.urlopen(req, timeout=15) as r:
                img = Image.open(io.BytesIO(r.read()))
                img.load()
            img = img.convert("RGB")
            self.cache[i] = img
        return img

    def frame(self, t):
        i, k = self.locate(t)
        img = self.sheet(i)
        if i == len(self.sheets) - 1:
            w, h = self.tile
        else:
            w, h = img.width // self.cols, img.height // self.rows
        x, y = (k % self.cols) * w, (k // self.cols) * h
        return img.crop((x, y, x + w, y + h))


class TileLoader:
    """Filmstrip tiles: storyboard frames when YouTube has them, else keyframes via ffmpeg.

    LIFO with a wanted() check, like the thumbnail loader: the tiles of the current view load first and
    tiles that scrolled away are skipped.
    """

    def __init__(self, src, call_soon, workers=3):
        self.src, self.call_soon = src, call_soon
        self.cv = threading.Condition()
        self.stack = []
        self.pending = set()
        self.cache = _LRU(400)
        self.alive = True
        for _ in range(1 if src.storyboard else workers):
            threading.Thread(target=self._work, daemon=True, name="tiles").start()

    def key(self, t):
        sb = self.src.storyboard
        if sb is not None:
            return sb.locate(t)
        return round(t, 1)

    def get(self, t, size, callback, wanted):
        k = self.key(t)
        img = self.cache.get((k, size))
        if img is not None:
            return img
        with self.cv:
            if (k, size) not in self.pending:
                self.pending.add((k, size))
                self.stack.append((k, t, size, callback, wanted))
                self.cv.notify()
        return None

    def _work(self):
        while True:
            with self.cv:
                while self.alive and not self.stack:
                    self.cv.wait()
                if not self.alive:
                    return
                k, t, size, cb, wanted = self.stack.pop()
            img = None
            if wanted():
                try:
                    if self.src.storyboard is not None:
                        img = self.src.storyboard.frame(t)
                    else:
                        img = grab_frame(self.src, t, (size[0] * 2, size[1] * 2), keyframe=True)
                    if img is not None:
                        img = img.resize(size, Image.LANCZOS) if img.size != size else img
                except Exception:
                    img = None
            with self.cv:
                self.pending.discard((k, size))
            if img is not None:
                self.cache[(k, size)] = img
                self.call_soon(cb)

    def close(self):
        with self.cv:
            self.alive = False
            self.cv.notify_all()


# ---- audio: download, waveform ------------------------------------------------------------------
class AudioTrack:
    """The small audio stream as a local file, plus its waveform (peak per 10 ms, 0..32767)."""

    MAX_DOWNLOAD = 200 * 1024 * 1024  # ~9 hours of preview audio; longer videos get no waveform

    def __init__(self, src, call_soon, on_progress):
        self.src, self.call_soon, self.on_progress = src, call_soon, on_progress
        self.path = None
        self.peaks = array("H")
        self.levels = []  # mip levels: levels[k][i] = max of peaks[i * 2**k:(i + 1) * 2**k]
        self.done = False
        self.error = None
        self.alive = True
        self._tmp = None
        threading.Thread(target=self._work, daemon=True, name="audio").start()

    def _work(self):
        try:
            if self.src.audio is None:
                raise RuntimeError("This video has no audio track.")
            if self.src.audio.startswith("http"):
                if (self.src.audio_size or 0) > self.MAX_DOWNLOAD:
                    raise RuntimeError("This video is too long for a waveform")
                self.path = self._download()
            else:
                self.path = self.src.audio
            if self.alive:
                self._envelope()
            self.done = True
            self.call_soon(self.on_progress, "done", 1.0)
        except Exception as ex:
            self.error = str(ex) or "Couldn't load the audio"
            self.call_soon(self.on_progress, "error", 0.0)
        finally:
            if self._tmp and (not self.alive or self.error):  # the worker deletes its own file (close() may be early)
                remove_now(self._tmp)

    def _download(self):
        """YouTube now and then refuses a link (HTTP 403) that works a moment later, or after reading the video
        again: try again, then with fresh links, before giving up."""
        path = self._tmp = temp_path(".audio")
        for attempt in range(3):
            try:
                fetch_to_file(self.src.audio, self.src.headers, path, self.src.audio_size,
                              lambda f: self.call_soon(self.on_progress, "download", f), lambda: self.alive,
                              relink=self.src.relink, limit=self.MAX_DOWNLOAD)
                return path
            except (OSError, http.client.HTTPException) as ex:
                if not self.alive:
                    raise
                code = getattr(ex, "code", None)
                if isinstance(ex, _BadAnswer):
                    raise RuntimeError(f"Couldn't load the waveform ({ex})") from ex
                if attempt == 2 or code in (403, 404, 410):  # relink already tried what can be tried
                    site = E.site_name(E.site_of(self.src.page or "")) or "The site"
                    raise RuntimeError(f"Couldn't load the waveform ({site} refused it, HTTP {code})"
                                       if code else "Couldn't load the waveform (the connection failed)") from ex
                time.sleep((1, 3)[attempt])

    def _envelope(self):
        rate = 2000  # plenty for an envelope; 20 samples per 10 ms peak
        step = rate // PEAKS_PER_SEC
        proc = _run(["-i", self.path, "-vn", "-ac", "1", "-ar", str(rate), "-f", "s16le", "pipe:1"])
        dur = self.src.duration or 1
        last_report = time.time()
        rest = b""
        try:
            while self.alive:
                data = proc.stdout.read(rate * 2 * 4)  # 4 s of audio
                if not data:
                    break
                data = rest + data
                usable = len(data) - len(data) % (step * 2)
                rest = data[usable:]
                samples = array("h")
                samples.frombytes(data[:usable])
                hi = [max(samples[i:i + step]) for i in range(0, len(samples), step)]
                lo = [min(samples[i:i + step]) for i in range(0, len(samples), step)]
                self.peaks.extend(min(32767, max(a, -b)) for a, b in zip(hi, lo))
                if time.time() - last_report > 0.5:
                    last_report = time.time()
                    self._build_levels()
                    self.call_soon(self.on_progress, "waveform", min(0.99, len(self.peaks) / PEAKS_PER_SEC / dur))
        finally:
            proc.kill()
        self._build_levels()

    def _build_levels(self):
        levels = [self.peaks]
        cur = self.peaks
        while len(cur) > 1:
            if len(cur) % 2:
                cur = cur + array("H", [cur[-1]])
            cur = array("H", map(max, cur[0::2], cur[1::2]))
            levels.append(cur)
        self.levels = levels

    def column_peaks(self, t0, t1, columns):
        """Peak (0..1) for each of `columns` pixel columns covering t0..t1; None where not loaded yet."""
        levels = self.levels
        if not levels or columns <= 0 or t1 <= t0:
            return [None] * max(0, columns)
        per_col = (t1 - t0) * PEAKS_PER_SEC / columns  # base peaks per column
        k = max(0, min(len(levels) - 1, int(math.log2(per_col)) if per_col >= 1 else 0))
        lvl = levels[k]
        scale = PEAKS_PER_SEC / (1 << k)
        out = []
        n = len(lvl)
        for c in range(columns):
            a = int((t0 + (t1 - t0) * c / columns) * scale)
            b = max(a + 1, int((t0 + (t1 - t0) * (c + 1) / columns) * scale))
            if a >= n or a < 0:
                out.append(None)
                continue
            out.append(max(lvl[a:min(b, n)]) / 32767)
        return out

    def find_sound(self, threshold_db=-40, min_sound=0.15):
        """(first, last) time with sound, or None. Short clicks under min_sound seconds are ignored."""
        p = self.peaks
        if not p:
            return None
        thr = int(32767 * 10 ** (threshold_db / 20))
        need = max(1, int(min_sound * PEAKS_PER_SEC))
        first = last = None
        run = 0
        for i, v in enumerate(p):
            run = run + 1 if v > thr else 0
            if run >= need:
                first = i - need + 1
                break
        run = 0
        for i in range(len(p) - 1, -1, -1):
            run = run + 1 if p[i] > thr else 0
            if run >= need:
                last = i + need
                break
        if first is None or last is None:
            return None
        return first / PEAKS_PER_SEC, last / PEAKS_PER_SEC

    def close(self):
        self.alive = False
        if self._tmp:
            remove_later(self._tmp)


# ---- audio output (Windows waveOut) ----------------------------------------------------------------
class _WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD), ("nSamplesPerSec", wintypes.DWORD),
                ("nAvgBytesPerSec", wintypes.DWORD), ("nBlockAlign", wintypes.WORD),
                ("wBitsPerSample", wintypes.WORD), ("cbSize", wintypes.WORD)]


class _WAVEHDR(ctypes.Structure):
    pass


_WAVEHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD),
                     ("dwBytesRecorded", wintypes.DWORD), ("dwUser", ctypes.c_size_t),
                     ("dwFlags", wintypes.DWORD), ("dwLoops", wintypes.DWORD),
                     ("lpNext", ctypes.POINTER(_WAVEHDR)), ("reserved", ctypes.c_size_t)]


class _MMTIME(ctypes.Structure):
    _fields_ = [("wType", wintypes.UINT), ("u", ctypes.c_uint32 * 2)]


class WaveOut:
    """Minimal PCM output: write() queues 16-bit stereo buffers; played() is the sample clock."""

    WHDR_DONE = 1
    TIME_SAMPLES = 2

    def __init__(self, rate=AUDIO_RATE, channels=2, buffers=6):
        self.winmm = ctypes.windll.winmm
        self.rate, self.channels = rate, channels
        fmt = _WAVEFORMATEX(1, channels, rate, rate * channels * 2, channels * 2, 16, 0)
        self.handle = wintypes.HANDLE()
        res = self.winmm.waveOutOpen(ctypes.byref(self.handle), wintypes.UINT(-1 & 0xFFFFFFFF), ctypes.byref(fmt),
                                     0, 0, 0)
        if res != 0:
            raise RuntimeError(f"No audio output (waveOut error {res})")
        self.slots = []  # (header, buffer)
        self.max_slots = buffers
        self.queued = 0  # samples written since opening (or reset)
        self.silence = False  # SoundOutputs: fill with silence
        self.closed = False
        self.failed = None  # why the device stopped taking sound, once it has
        self.lock = threading.RLock()  # the UI thread pauses / closes while the audio thread writes

    def write(self, data, alive=lambda: True):
        while alive():
            with self.lock:
                if self.closed or not alive():
                    return False
                self._recycle()
                if len(self.slots) < self.max_slots:
                    buf = ctypes.create_string_buffer(data, len(data))
                    hdr = _WAVEHDR()
                    hdr.lpData = ctypes.cast(buf, ctypes.c_void_p)
                    hdr.dwBufferLength = len(data)
                    size = ctypes.sizeof(_WAVEHDR)
                    res = self.winmm.waveOutPrepareHeader(self.handle, ctypes.byref(hdr), size)
                    if res == 0:
                        res = self.winmm.waveOutWrite(self.handle, ctypes.byref(hdr), size)
                        if res != 0:
                            self.winmm.waveOutUnprepareHeader(self.handle, ctypes.byref(hdr), size)
                    if res != 0:  # the device doesn't take sound any more (unplugged...): don't wait for a slot that never frees
                        self.failed = f"waveOut error {res}"
                        return False
                    self.slots.append((hdr, buf))
                    self.queued += len(data) // (2 * self.channels)
                    return True
            time.sleep(0.005)
        return False

    def _recycle(self):
        size = ctypes.sizeof(_WAVEHDR)
        keep = []
        for hdr, buf in self.slots:
            if hdr.dwFlags & self.WHDR_DONE:
                self.winmm.waveOutUnprepareHeader(self.handle, ctypes.byref(hdr), size)
            else:
                keep.append((hdr, buf))
        self.slots = keep

    def pending(self):
        with self.lock:
            if self.closed:
                return 0
            self._recycle()
            return len(self.slots)

    def pause(self):
        with self.lock:
            if not self.closed:
                self.winmm.waveOutPause(self.handle)

    def resume(self):
        with self.lock:
            if not self.closed:
                self.winmm.waveOutRestart(self.handle)

    def set_volume(self, v):
        """0..1, applies at once (also to sound already queued)."""
        level = int(max(0.0, min(1.0, v)) * 0xFFFF)
        with self.lock:
            if not self.closed:
                self.winmm.waveOutSetVolume(self.handle, wintypes.DWORD(level | (level << 16)))

    def played(self):
        """Samples actually played so far."""
        with self.lock:
            if self.closed:
                return 0
            t = _MMTIME()
            t.wType = self.TIME_SAMPLES
            self.winmm.waveOutGetPosition(self.handle, ctypes.byref(t), ctypes.sizeof(t))
            return t.u[0]

    def reset(self):
        """Drop everything queued; the sample clock starts again at 0."""
        with self.lock:
            if not self.closed:
                self.winmm.waveOutReset(self.handle)
                self._recycle()
                self.queued = 0

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            self.winmm.waveOutReset(self.handle)
            self._recycle()
            for hdr, _buf in self.slots:
                self.winmm.waveOutUnprepareHeader(self.handle, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR))
            self.slots = []
            self.winmm.waveOutClose(self.handle)


class SoundOutputs:
    """Sound outputs kept open and playing silence between plays, handed to each Player in turn.

    Sound effects that run per stream (Nahimic, Realtek, Dolby, loudness levelling...) start from scratch when a
    stream starts and sound wrong for about a second; other apps keep one stream running, and so does this: an
    output lent to a player is never emptied, paused or restarted for it. Silence plays on until the player's
    sound is ready and is queued right behind it; when the player stops, what it had queued plays on muted.
    After IDLE_AFTER seconds without wake() the silence pauses (a playing stream keeps Windows from sleeping)."""

    IDLE_AFTER = 120
    SILENCE = bytes(AUDIO_RATE // 50 * 4)  # 20 ms; at most a few queued, so a player's sound starts soon after

    def __init__(self, count=2):
        self.lock = threading.Lock()
        self.free, self.busy = [], set()
        self.closed = False
        self.last_wake = time.monotonic()
        self.warm = True
        try:
            for _ in range(count):
                w = WaveOut()
                w.set_volume(0.0)
                w.silence = True
                self.free.append(w)
        except Exception:
            pass  # no sound device (or fewer outputs): players open their own or play without sound
        self.all = list(self.free)
        if self.all:
            threading.Thread(target=self._feed, daemon=True, name="sound-warm").start()

    def _feeding(self, w):
        return not self.closed and self.warm and w.silence

    def _feed(self):
        while not self.closed:
            with self.lock:
                if self.warm and time.monotonic() - self.last_wake > self.IDLE_AFTER and not self.busy:
                    self.warm = False
                    for w in self.free:
                        w.pause()
                        w.reset()
            for w in self.all:
                try:
                    if self._feeding(w) and w.pending() < 3:
                        w.write(self.SILENCE, lambda w=w: self._feeding(w))
                except Exception:
                    pass
            time.sleep(0.008)

    def wake(self):
        """Something happened in the window: keep (or start again) playing silence."""
        with self.lock:
            self.last_wake = time.monotonic()
            if not self.warm and not self.closed:
                self.warm = True
                for w in self.free:
                    w.resume()

    def take(self):
        """An open output, still playing silence (the player ends it with start()), or None."""
        with self.lock:
            if self.closed or not self.free:
                return None
            w = self.free.pop(0)
            self.busy.add(w)
            self.last_wake = time.monotonic()
            if not self.warm:
                self.warm = True
                for f in self.free + [w]:
                    f.resume()
        return w

    @staticmethod
    def start(w):
        """The player's sound comes next: no more silence. Returns where it will start on w's sample clock."""
        with w.lock:
            w.silence = False
            return w.queued

    def give(self, w):
        """Back from a player that stopped: what it queued plays on muted, then silence again."""
        with w.lock:
            w.set_volume(0.0)
            w.resume()  # (if it stopped while waiting for data)
            w.silence = True
        with self.lock:
            self.busy.discard(w)
            if self.closed:
                w.close()
                return
            self.free.append(w)
            self.last_wake = time.monotonic()

    def close(self):
        with self.lock:
            self.closed = True
            free, self.free = self.free, []
        for w in free:
            w.close()


# ---- playback ------------------------------------------------------------------------------------
class Player:
    """Plays t0..t1 with sound. The UI loop calls update(), frame_due() and position(); the rest is threads.

    Playback only runs while there is picture and sound to play. When either runs dry (the network is slow or a
    connection dropped) everything pauses, `buffering` is True, and it carries on by itself once there's enough
    again. A stream that ends too early is reopened where it stopped.
    """

    BUFFER = 0.7  # seconds of video decoded before playing / resuming
    AUDIO_BUFFER = 0.2  # seconds of sound queued before playing / resuming
    RETRIES = 5  # reopening a stream this often without getting anything new: give up
    FRAME_BUDGET = 48 * 1024 * 1024  # bytes of decoded pictures waiting to be shown

    def __init__(self, src, audio_path, t0, t1, size, volume=1.0, outputs=None):
        """audio_path: local copy of the sound, or None to stream it from src.audio. outputs: SoundOutputs to
        borrow an already open (settled) sound output from."""
        self.volume = volume
        self.src, self.t0 = src, t0
        self.t1 = min(t1 if t1 is not None else src.duration, src.duration)
        self.show_size = size  # what the window shows
        w, h = size
        s = 1.0  # no use decoding more pixels than the stream has (a 360p stream on a big canvas): scaled up when shown
        if src.width >= 64 and src.height >= 64:
            s = min(1.0, src.width / w, src.height / h)
        self.size = (max(2, int(w * s) // 2 * 2), max(2, int(h * s) // 2 * 2)) if s < 1.0 else size
        fps = src.fps or 25
        self.FPS = max(1, int(round(fps if fps <= 31 else fps / 2)))  # 50/60 fps sources: every second frame
        # about 4 seconds of picture ahead, but never more than FRAME_BUDGET bytes (and always enough for BUFFER)
        frame_bytes = self.size[0] * self.size[1] * 3
        self.frames = queue.Queue(maxsize=max(int(self.FPS * self.BUFFER) + 3,
                                              min(self.FPS * 4, self.FRAME_BUDGET // max(1, frame_bytes))))
        self.sound_error = None  # the sound output stopped working (the picture goes on without sound)
        self.alive = True
        self.buffering = True  # waiting for data (shown as "Loading…")
        self.video_done = False
        self.error = None  # the picture stream was lost for good
        self.dropped = 0
        self.wave = None
        self.written = 0  # samples handed to the sound card
        self.audio_eof = True  # nothing more will be written
        self.audio_drained = True  # and all of it was played
        self._wall = True  # the clock is the wall clock (no sound, or the sound is over)
        self._base_pos, self._base_wall = t0, time.perf_counter()
        self._procs = []
        self._outputs = None
        self._released = False  # stop() gave back / closed the sound output
        self._started = True  # sound goes to the output (a borrowed one: from start(), at sample _base on)
        self._base = 0
        self._held = []  # a borrowed output's sound until then
        self._hold = threading.Lock()
        self._volume_on = True
        path = audio_path or src.audio
        if path:
            try:
                self.wave = outputs.take() if outputs is not None else None
                if self.wave is not None:
                    self._outputs = outputs
                    self._started = self._volume_on = False  # silence plays on meanwhile, nothing paused
                else:
                    self.wave = WaveOut()
                    self.wave.set_volume(volume)
                    self.wave.pause()  # update() starts it once there is enough of everything
                self.audio_eof = self.audio_drained = self._wall = False
            except Exception:
                self.wave = None  # no sound device: play without sound
        if self.wave is not None:
            threading.Thread(target=self._audio, args=(path,), daemon=True, name="play-audio").start()
        threading.Thread(target=self._video, daemon=True, name="play-video").start()

    # ---- streams (threads) -----------------------------------------------------------------------
    def _open(self, args, **kw):
        proc = _run(args, **kw)
        self._procs.append(proc)
        if not self.alive:
            proc.kill()
        return proc

    def _pieces(self, path, args, block, unit, seconds, until=None, **kw):
        """Decoded data from t0 on in blocks of up to `block` bytes (always whole `unit`s), reopening the stream
        when it ends too early. seconds(bytes so far) says how far that is; until: where this stream ends, when
        that's before src.duration. Returns False when it was lost."""
        total = fails = 0
        end = min(self.t1, self.src.duration, until or self.src.duration) - 1.5  # (lengths are rounded: may end earlier)
        while self.alive:
            t = self.t0 + seconds(total)
            pre, url = _stream(path, self.src.headers, self.src)
            proc = self._open([*pre, "-ss", f"{t:.4f}", "-i", url, "-t", f"{self.t1 - t:.4f}", *args], **kw)
            got = 0
            try:
                while self.alive:
                    data = proc.stdout.read(block)
                    whole = len(data) - len(data) % unit
                    if whole:
                        got += whole
                        total += whole
                        yield data[:whole]
                    if len(data) < block:
                        break
            finally:
                proc.kill()
                proc.wait()
                proc.stdout.close()
                if proc in self._procs:
                    self._procs.remove(proc)
            if self.t0 + seconds(total) >= end:  # (even with nothing at all: from just before the end there may be
                return True                         # no picture left, as it often ends a little before the sound)
            fails = 0 if got else fails + 1
            if not path.startswith("http"):  # a file on this PC doesn't come back by asking again: it just ends early
                return total > 0
            if fails >= self.RETRIES:
                return False
            time.sleep(min(2.0, 0.25 * (fails + 1)))
        return True

    def _audio(self, path):
        args = ["-vn", "-ac", "2", "-ar", str(AUDIO_RATE), "-f", "s16le", "pipe:1"]
        alive = lambda: self.alive
        try:
            for data in self._pieces(path, args, AUDIO_RATE // 20 * 4, 4, lambda n: n / 4 / AUDIO_RATE):
                with self._hold:
                    if not self._started:  # a borrowed output: keep it until update() says start
                        self._held.append(data)
                        self.written += len(data) // 4
                        held = True
                    else:
                        held = False
                if held:
                    while self.alive and not self._started and self.written > AUDIO_RATE * 0.6:
                        time.sleep(0.005)
                    continue
                if not self._flush_held() or not self.wave.write(data, alive):
                    break
                self.written += len(data) // 4
            while self.alive and not self._started:  # all of it fit in what was held
                time.sleep(0.005)
            self._flush_held()
        except Exception:
            pass
        finally:
            if self.wave is not None and self.wave.failed and self.alive:
                self.sound_error = "The sound output stopped working, so the rest plays without sound."
            self.audio_eof = True
            while self.alive and self.wave.pending():
                time.sleep(0.02)
            self.audio_drained = True

    def _flush_held(self):
        held, self._held = self._held, []
        for data in held:
            if not self.wave.write(data, lambda: self.alive):
                return False
        return True

    def _played(self):
        """Samples of this player's sound played so far."""
        if not self._started:
            return 0
        return max(0, self.wave.played() - self._base)

    def _video(self):
        w, h = self.size
        size = w * h * 3
        args = ["-an", "-vf", f"fps={self.FPS},scale={w}:{h}:force_original_aspect_ratio=decrease,"
                              f"pad={w}:{h}:-1:-1:color=black", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"]
        pieces = self._pieces(self.src.video, args, size, size, lambda n: n / size / self.FPS, self.src.video_end,
                              bufsize=size * 2)
        i = 0
        complete = False
        try:
            while True:
                try:
                    data = next(pieces)
                except StopIteration as stop:
                    complete = bool(stop.value)
                    break
                pts = self.t0 + i / self.FPS
                i += 1
                img = Image.frombuffer("RGB", (w, h), data, "raw", "RGB", 0, 1)
                while self.alive:
                    try:
                        self.frames.put((pts, img), timeout=0.05)
                        break
                    except queue.Full:
                        continue
        except Exception as ex:
            self.error = str(ex)
        finally:
            if not complete and self.alive and self.error is None:
                self.error = ("The connection was lost" if str(self.src.video).startswith("http")
                              else "The video file couldn't be read")
            self.video_done = True

    # ---- clock (UI thread) -----------------------------------------------------------------------
    def update(self):
        """Call from the UI loop: pauses when data runs out, resumes when there's enough again."""
        if not self.alive:
            return
        now = time.perf_counter()
        if not self._volume_on and self._started and self.wave.played() >= self._base:
            # a borrowed output: the sound before ours (muted) is over
            self._volume_on = True
            self.wave.set_volume(self.volume)
        if not self._wall and self.audio_drained:
            # the sound is over (it is often a little shorter than the picture): go on without it
            self._base_pos, self._base_wall = self.t0 + self.written / AUDIO_RATE, now
            self._wall = True
        need = not self.video_done and self.frames.qsize() < (max(1, int(self.FPS * self.BUFFER)) if self.buffering
                                                              else 1)
        if not self._wall and not self.audio_eof:
            ahead = (self.written - self._played()) / AUDIO_RATE
            need = need or ahead < (self.AUDIO_BUFFER if self.buffering else 0.005)
        if need == self.buffering:
            return
        if need:
            if self._wall:
                self._base_pos += now - self._base_wall
            else:
                self.wave.pause()
        else:
            self._base_wall = now
            if self.wave is not None:
                if not self._started:
                    with self._hold:
                        self._base = self._outputs.start(self.wave)
                        self._started = True
                self.wave.resume()
        self.buffering = need

    def set_volume(self, v):
        self.volume = v
        if self.wave is not None and self.alive and self._volume_on:
            try:
                self.wave.set_volume(v)
            except Exception:
                pass

    def position(self):
        """Current playback time (the sound card's clock while there is sound)."""
        if not self._wall:
            pos = self.t0 + self._played() / AUDIO_RATE
        elif self.buffering:
            pos = self._base_pos
        else:
            pos = self._base_pos + time.perf_counter() - self._base_wall
        return min(self.t1, pos)

    def next_due_in(self):
        """Seconds until the next queued frame is due (for scheduling the UI loop)."""
        try:
            pts = self.frames.queue[0][0]
        except IndexError:
            return 0.015
        return max(0.0, pts - self.position())

    def frame_due(self):
        """Latest decoded frame whose time has come (drops late ones), or None."""
        now = self.position()
        due = None
        while True:
            try:
                pts, img = self.frames.queue[0]
            except IndexError:
                break
            if pts > now + 0.5 / self.FPS:
                break
            try:
                if due is not None:
                    self.dropped += 1
                due = self.frames.get_nowait()
            except queue.Empty:
                break
        if due is not None and due[1].size != tuple(self.show_size):  # (decoded at the stream's own size)
            due = (due[0], due[1].resize(self.show_size, Image.BILINEAR))
        return due

    def finished(self):
        if self.video_done and self.frames.empty() and (self.audio_drained or self.error):
            return True
        return self.position() >= self.t1 - 0.01

    def stop(self):
        self.alive = False
        for p in list(self._procs):
            try:
                p.kill()
            except Exception:
                pass
        if self.wave is not None and not self._released:
            self._released = True
            try:
                if self._outputs is not None:
                    # the output goes on to others: from here on the clock stands where it stopped
                    self._base_pos, self._wall, self.buffering = self.position(), True, True
                    self._outputs.give(self.wave)
                else:
                    self.wave.close()
            except Exception:
                pass


__all__ = ["Source", "fetch_source", "local_source", "grab_frame", "FrameGrabber", "Storyboard", "TileLoader",
           "AudioTrack", "WaveOut", "SoundOutputs", "Player", "PEAKS_PER_SEC", "sweep_temp",
           "forget_preview_copies"]
