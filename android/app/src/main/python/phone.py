"""The Android app's queue: what the desktop window does around its cards, without a window.

Kotlin calls these functions. The screen asks state(version) a few times a second and redraws when it changed; the
download service asks next_job() and run(uid, folder) one video at a time, and publish the file through MediaStore
before it calls saved(). The rules are the desktop's own (ytdown.item, ytdown.queue_store, the engine), so a link
reads and downloads the same as on Windows.
"""

import json
import os
import re
import threading
import time
from collections import deque

from ytdown import engine as E
from ytdown import names as N
from ytdown import queue_store as Q
from ytdown.item import Item, fit_site, pick_quality, trim_link

LOADERS = 6  # threads reading video info (engine.read_raw spaces the reads on each site)
CANCELLED = "Cancelled. Retry continues where it stopped."
CANCELLED_PROCESSING = "Cancelled while it was processed. Retry downloads it again."
LOG_KEEP = 200

_lock = threading.RLock()
_items = []
_version = 0
_store = None
_settings_path = None
_site_defaults = {}
_defaults_site = "youtube"
_to_load = deque()
_loaders = 0
_cancel = threading.Event()  # Cancel: stops the running download; the rest wait
_running = None  # uid of the video the service is downloading
_log = deque(maxlen=LOG_KEEP)  # (time, level, title, detail)


# ---- start, settings ---------------------------------------------------------------------------------------------
def start(data_dir):
    """Load the defaults and the saved queue (once per app process). Returns how many videos came back."""
    global _store, _settings_path
    with _lock:
        if _store is not None:
            return len(_items)
        os.makedirs(data_dir, exist_ok=True)
        _settings_path = os.path.join(data_dir, "settings.json")
        _load_settings()
        _store = Q.QueueStore(data_dir)
        items = _store.load()
        for it in items:
            if it.settings is None:
                it.settings = defaults_for(it.url).copy()
        _items.extend(items)
        _touch()
    _load([it for it in items if it.status == "fetching"])
    return len(items)


def _load_settings():
    global _defaults_site
    try:
        with open(_settings_path, encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    s = s if isinstance(s, dict) else {}
    saved = s.get("site_defaults") if isinstance(s.get("site_defaults"), dict) else {}
    # (the desktop's rule: every site starts as YouTube's, SoundCloud and Spotify as Audio only)
    youtube = E.Settings.from_dict(saved.get("youtube"))
    _site_defaults["youtube"] = youtube
    for site in E.DEFAULT_SITES[1:]:
        if isinstance(saved.get(site), dict):
            st = E.Settings.from_dict(saved[site])
        else:
            st = youtube.copy()
            if site in ("soundcloud", "spotify"):
                st.mode = "Audio only"
        st.mode = E.fit_mode(site, st.mode)
        _site_defaults[site] = st
    for st in _site_defaults.values():
        st.audio_lang = None
    if s.get("defaults_site") in E.DEFAULT_SITES:
        _defaults_site = s["defaults_site"]


def _save_settings():
    data = {"site_defaults": {k: {f: v for f, v in st.__dict__.items() if f != "audio_lang"}
                              for k, st in _site_defaults.items()},
            "defaults_site": _defaults_site}
    tmp = _settings_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(Q.dumps(data))
    os.replace(tmp, _settings_path)


def defaults_for(url):
    return _site_defaults[E.defaults_key(E.site_of(url))]


def _touch():
    """Something on screen changed: the next state() sends it, and the queue is saved."""
    global _version
    _version += 1
    if _store is not None:
        _store.save(_items)


def log(level, title, detail=""):
    with _lock:
        _log.append((time.strftime("%H:%M:%S"), level, title, detail))
        _touch()


def clear_log():
    with _lock:
        _log.clear()
        _touch()


# ---- adding ------------------------------------------------------------------------------------------------------
def add(text):
    """Links in a pasted or shared text (the desktop's rules). Returns how many cards were added; 0 = no link."""
    urls = [trim_link(u) for u in re.findall(
        r"https?://\S+|spotify:(?:user:[^:\s]+:)?(?:track|album|playlist|artist|episode|show):\w+", text or "")]
    if not urls:
        urls = ["https://" + trim_link(t) for t in (text or "").split()
                if re.match(r"(?:www\.)?[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}/\S", t, re.I) or t.lower().startswith("www.")]
    if not urls:
        log("warn", "That doesn't look like a link", (text or "").strip()[:60])
        return 0
    added = []
    for url in urls:
        url = E.social_url(url)
        kind = E.classify_link(url)
        if kind == "video_in_playlist":
            url = E.video_url(url)  # (the playlist picker comes in a later version: the video itself)
        it = Item(url)
        it.settings = defaults_for(url).copy()
        fit_site(it)
        if kind == "playlist":
            it.status, it.error = "unavailable", "Playlists can't be added in this version of the phone app yet."
            log("warn", "Playlists come in a later version", url)
        with _lock:
            _items.append(it)
            _touch()
        if it.status == "fetching":
            added.append(it)
    _load(added)
    return len(urls)


def _load(items):
    global _loaders
    with _lock:
        _to_load.extend(items)
        while _loaders < min(LOADERS, len(_to_load)):
            _loaders += 1
            threading.Thread(target=_load_work, daemon=True, name="info").start()


def _load_work():
    global _loaders
    while True:
        with _lock:
            if not _to_load:
                _loaders -= 1
                return
            it = _to_load.popleft()
            if it not in _items or it.status != "fetching":
                continue
            ticket = E.read_ticket(it.url)
        try:
            info = E.fetch_video(it.url, ticket=ticket)
        except E.MultiVideo as multi:
            _split_post(it, multi)
        except E.IsPlaylist:
            _info_failed(it, "This link is a playlist; playlists come in a later version of the phone app.")
        except Exception as ex:
            block = E.block_reason(ex)
            _info_failed(it, E.clean_error(ex), block, E.is_transient(ex))
            if block:  # asking that site for the rest would only make it last longer
                site = E.limit_key(it.url)
                with _lock:
                    rest = [r for r in _to_load if E.limit_key(r.url) == site]
                    for r in rest:
                        _to_load.remove(r)
                        if r.status == "fetching":
                            r.status, r.error = "blocked", f"{block}. Wait a while, then Retry."
                    _touch()
        else:
            _info_ready(it, info)


def _info_ready(it, info):
    with _lock:
        if it not in _items:
            return
        it.info = info
        it.title = info.title
        it.settings.quality = pick_quality(defaults_for(it.url).quality, info.heights)
        fit_site(it)
        if not it.filename.strip():
            it.filename = E.safe_filename(info.title)
        it.status = "ready"
        _touch()


def _info_failed(it, message, block="", transient=False):
    with _lock:
        if it not in _items or it.status != "fetching":
            return
        name = (it.title or it.url)[:50]
        if block:
            it.status, it.error = "blocked", f"{block}. Wait a while, then Retry."
            level = "warn"
        elif transient:
            it.status, it.error = "blocked", f"Not loaded: {message}. Retry when the connection works."
            level = "warn"
        else:
            it.status, it.error = "unavailable", message
            level = "error"
        _log.append((time.strftime("%H:%M:%S"), level, "Not loaded" if level == "warn" else "Can't download",
                     f"{name}: {message}"))
        _touch()


def _split_post(it, multi):
    with _lock:
        if it not in _items:
            return
        news = []
        for url, raw in zip(multi.urls, multi.infos):
            info = E.video_info(raw, url)
            n = Item(url, info.title, info.channel, info.duration, info.video_id)
            n.settings = it.settings.copy()
            n.info, n.status = info, "ready"
            n.settings.quality = pick_quality(defaults_for(url).quality, info.heights)
            n.filename = E.safe_filename(info.title)
            news.append(n)
        k = _items.index(it)
        _items[k:k + 1] = news
        _log.append((time.strftime("%H:%M:%S"), "info", f"The post has {len(news)} videos: a card for each", ""))
        _touch()


# ---- what the screen shows ---------------------------------------------------------------------------------------
def format_line(it):
    """What will be saved, as the card's bottom line: "Video + audio · 1080p · MP4 · H.264"."""
    s = it.settings
    if s is None:
        return ""
    if s.mode == E.CHAPTERS_ONLY:
        return f"{s.mode} · {s.chapters_format}"
    if s.mode == "Audio only":
        quality = "" if s.audio_format in E.LOSSLESS else f" · {s.audio_quality}"
        return f"{s.mode} · {s.audio_format}{quality}"
    return f"{s.mode} · {s.quality} · {s.video_format}"


def _card(it):
    info = it.info
    meta = " · ".join(x for x in ((info.channel if info else it.channel), E.fmt_duration(info.duration if info else
                                                                                          it.duration)) if x)
    return {"uid": it.uid, "url": it.url, "site": E.site_of(it.url), "title": it.title or it.url,
            "meta": meta, "status": it.status, "pill": it.pill_text or "", "detail": it.detail or "",
            "error": it.error or "", "frac": it.frac, "line": format_line(it), "thumb": it.thumb_url or "",
            "mode": it.settings.mode if it.settings else "", "saved": it.path or "",
            "uri": getattr(it, "uri", "") or "", "mime": _mime(it.path) if it.path else ""}


def summary():
    """The bottom bar's line, as the desktop counts: "1 done · 2 ready · 1 failed"."""
    counts = {}
    for it in _items:
        counts[it.status] = counts.get(it.status, 0) + 1
    parts = []
    for status, word in (("done", "done"), ("downloading", "downloading"), ("processing", "processing"),
                         ("queued", "queued"), ("fetching", "loading"), ("ready", "ready"), ("failed", "failed"),
                         ("cancelled", "cancelled"), ("blocked", "not loaded"), ("unavailable", "unavailable")):
        if counts.get(status):
            parts.append(f"{counts[status]} {word}")
    return " · ".join(parts) or "Add videos to get started"


def state(known=-1):
    """Everything the main screen shows, as JSON; "" when nothing changed since version `known`."""
    with _lock:
        if known == _version:
            return ""
        startable = sum(1 for it in _items if it.status in ("ready", "failed", "cancelled") and it.info is not None)
        return json.dumps({
            "version": _version, "cards": [_card(it) for it in _items], "summary": summary(),
            "startable": startable, "busy": any(it.status in ("queued", "downloading", "processing") for it in _items),
            "log": list(_log),
        })


# ---- queue actions -----------------------------------------------------------------------------------------------
def _find(uid):
    return next((it for it in _items if it.uid == uid), None)


def queue_one(uid):
    """A card's Download / Retry button. Returns True when the service has something to do."""
    with _lock:
        it = _find(uid)
        if it is None:
            return False
        if it.status in ("blocked", "unavailable") or it.info is None:  # its info was never read: read again
            if it.status in ("blocked", "unavailable"):
                it.status, it.error = "fetching", ""
                _touch()
                _load([it])
            return False
        if it.status in ("ready", "failed", "cancelled"):
            it.status, it.detail, it.error, it.frac, it.pill_text = "queued", "", "", 0.0, None
            _cancel.clear()
            _touch()
        return any(i.status == "queued" for i in _items)


def queue_all():
    """Download all."""
    with _lock:
        for it in _items:
            if it.status in ("ready", "failed", "cancelled") and it.info is not None:
                it.status, it.detail, it.error, it.frac, it.pill_text = "queued", "", "", 0.0, None
        _cancel.clear()
        _touch()
        return any(i.status == "queued" for i in _items)


def retry_failed():
    """Menu > Retry failed: the ones never loaded are read again, failed and cancelled downloads go again.
    Returns True when the service has something to do."""
    with _lock:
        again = [it for it in _items if it.status in ("blocked", "unavailable") and it.info is None]
        for it in again:
            it.status, it.error = "fetching", ""
        for it in _items:
            if it.status in ("failed", "cancelled") and it.info is not None:
                it.status, it.detail, it.error, it.frac, it.pill_text = "queued", "", "", 0.0, None
        _cancel.clear()
        _touch()
    _load(again)
    return any(i.status == "queued" for i in _items)


def cancel():
    """Cancel: the running download stops (Retry continues it), the queued ones go back to ready."""
    with _lock:
        _cancel.set()
        for it in _items:
            if it.status == "queued":
                it.status = "ready"
        _touch()


def remove(uid):
    with _lock:
        it = _find(uid)
        if it is None or it.uid == _running:
            return False
        _items.remove(it)
        E.remove_work_dir(it.work_outdir, it.uid) if it.work_outdir else None
        _touch()
        return True


def clear_finished():
    with _lock:
        _items[:] = [it for it in _items if it.status not in ("done", "unavailable")]
        _touch()


def remove_all():
    with _lock:
        for it in list(_items):
            if it.uid != _running and it.status not in ("downloading", "processing"):
                _items.remove(it)
                if it.work_outdir:
                    E.remove_work_dir(it.work_outdir, it.uid)
        _touch()


def remove_question(uid=""):
    """The desktop's question before removing videos that aren't downloaded yet (a card's Remove: uid; Remove all:
    ""). JSON [title, text, keep, remove], or "" when nothing unfinished goes (no question)."""
    with _lock:
        if uid:
            doomed = [it for it in _items if it.uid == uid]
        else:
            doomed = [it for it in _items if it.status not in ("downloading", "processing")]
        todo = sum(1 for it in doomed if it.status not in ("done", "unavailable"))
        if not todo:
            return ""
        n = len(doomed)
        title = "Remove the video from the queue?" if n == 1 else f"Remove all {n} videos from the queue?"
        if n == 1:
            text = ("It isn't downloaded yet. Its name, cut and settings are lost, and a partly downloaded file is "
                    "deleted. This can't be undone.")
        else:
            text = (f"{'None of them are downloaded' if todo == n else f'{todo} of them are not downloaded'} yet. "
                    "Their names, cuts and settings are lost, and partly downloaded files are deleted. This can't be "
                    "undone.")
        if todo < n:
            text += " Finished files stay in the folder."
        if not uid and any(it.status in ("downloading", "processing") for it in _items):
            text += " The video being downloaded now stays."
        return json.dumps([title, text, "Keep it" if n == 1 else "Keep them", "Remove" if n == 1 else "Remove all"])


def cancel_question():
    """The desktop's question before Cancel: JSON [title, text, keep, stop], or "" when nothing is downloading."""
    with _lock:
        left = sum(1 for it in _items if it.status in ("queued", "downloading", "processing"))
        if not left:
            return ""
        what = "1 video is" if left == 1 else f"{left} videos are"
        return json.dumps(["Stop downloading?",
                           f"{what} still to download. {'It stays' if left == 1 else 'They stay'} in the queue: "
                           "Download all continues them, and the video being downloaded now continues where it "
                           "stopped.", "Keep downloading", "Stop"])


# ---- defaults ----------------------------------------------------------------------------------------------------
def defaults_state():
    """The Defaults screen: the chosen site's defaults and every choice, as JSON."""
    with _lock:
        s = _site_defaults[_defaults_site]
        return json.dumps({
            "site": _defaults_site,
            "sites": [[k, E.defaults_name(k)] for k in E.DEFAULT_SITES],
            "modes": list(E.site_modes(_defaults_site if _defaults_site != "other" else "")),
            "settings": {k: v for k, v in s.__dict__.items() if isinstance(v, (str, int, float, bool)) or v is None},
            "qualities": ["Best", "2160p", "1440p", "1080p", "720p", "480p", "360p"],
            "video_formats": list(E.VIDEO_FORMATS), "audio_formats": list(E.AUDIO_FORMATS),
            "audio_qualities": list(E.AUDIO_QUALITIES), "chapter_formats": list(E.CHAPTER_FORMATS),
            "lossless": list(E.LOSSLESS),
            "in_queue": sum(1 for it in _items if E.defaults_key(E.site_of(it.url)) == _defaults_site
                            and it.status in ("ready", "failed", "cancelled", "fetching")),
        })


def set_defaults_site(site):
    global _defaults_site
    with _lock:
        if site in _site_defaults:
            _defaults_site = site
            _save_settings()


def set_default(key, value):
    """One of the Defaults screen's choices."""
    with _lock:
        s = _site_defaults[_defaults_site]
        if key in s.__dataclass_fields__:
            old = getattr(s, key)
            setattr(s, key, type(old)(value) if isinstance(old, (bool, int, float)) and not isinstance(value, str)
                    else value)
            _save_settings()


def apply_defaults():
    """Apply to <site> videos in queue."""
    with _lock:
        n = 0
        for it in _items:
            if E.defaults_key(E.site_of(it.url)) == _defaults_site and it.status in ("ready", "failed", "cancelled",
                                                                                     "fetching"):
                it.settings = _site_defaults[_defaults_site].copy()
                if it.info is not None:
                    it.settings.quality = pick_quality(it.settings.quality, it.info.heights)
                fit_site(it)
                n += 1
        _touch()
        return n


# ---- the download service ----------------------------------------------------------------------------------------
def next_job():
    """The next queued video's uid (it becomes "downloading"), or "" when there is none."""
    global _running
    with _lock:
        it = next((i for i in _items if i.status == "queued"), None)
        if it is None or _cancel.is_set():
            _running = None
            return ""
        _running = it.uid
        it.status, it.frac, it.detail, it.pill_text = "downloading", 0.0, "Starting…", None
        s = it.settings
        what = s.audio_format if s.mode == "Audio only" else f"{s.quality} · {s.video_format}"
        _log.append((time.strftime("%H:%M:%S"), "info", f"Downloading {it.title[:60]}", f"{s.mode} · {what}"))
        _touch()
        return it.uid


def notice():
    """The notification's text for the running video: (title, line, percent or -1) as JSON."""
    with _lock:
        it = _find(_running) if _running else None
        if it is None:
            return json.dumps(["", "", -1])
        pct = int(it.frac * 100) if it.status == "downloading" and it.frac else -1
        return json.dumps([it.title, it.detail, pct])


def run(uid, outdir):
    """Download and process one video into outdir (the app's cache). Returns JSON {"status", "path", "mime"}:
    "done" with the file for Kotlin to publish, else "failed" / "cancelled" / "blocked" (the card says why)."""
    with _lock:
        it = _find(uid)
        if it is None:
            return json.dumps({"status": "gone"})
        s = it.settings.copy()
        if it.work_outdir and os.path.normpath(it.work_outdir) != os.path.normpath(outdir):
            E.remove_work_dir(it.work_outdir, it.uid)
        it.work_outdir = outdir
        name = N.check(it.filename if (it.filename or "").strip(" .") else (it.title or "video"),
                       max_len=N.room(outdir))[0]
    started = time.time()
    last = [0.0]
    both = s.mode == "Video + audio"

    def progress(d):
        if _cancel.is_set():
            raise E.DownloadCancelled("Cancelled")
        if d["status"] != "downloading":
            return
        now = time.time()
        if now - last[0] < 0.3:
            return
        last[0] = now
        done = d.get("downloaded_bytes") or 0
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        stream = ""
        if both:
            stream = "Audio · " if (d.get("info_dict") or {}).get("vcodec") == "none" else "Video · "
        parts = [f"{E.fmt_bytes(done)} of {E.fmt_bytes(total)}" if total else E.fmt_bytes(done)]
        if d.get("speed"):
            parts.append(f"{E.fmt_bytes(d['speed'])}/s")
        if d.get("eta") is not None:
            parts.append(f"{E.fmt_duration(d['eta']) or '0:00'} left")
        with _lock:
            if total:
                it.frac = done / total
                it.pill_text = f"{it.frac * 100:.0f}%"
            it.detail = stream + " · ".join(parts)
            _touch_quiet()

    def postproc(d):
        if d["status"] != "started":
            return
        label = {"Merger": "Merging video and audio…", "ExtractAudio": "Converting audio…",
                 "VideoRemuxer": "Changing container…", "EmbedThumbnail": "Adding cover art…",
                 "Metadata": "Writing tags…", "SourceTags": "Writing tags…", "VideoThumb": "Adding thumbnail…",
                 "Cut": "Cutting…", "ToVP9": "Converting to WebM…", "Subs": "Adding subtitles…"}.get(
            d.get("postprocessor"))
        if label:
            with _lock:
                it.status, it.detail, it.pill_text = "processing", label, None
                _touch_quiet()

    def finish(status, error="", detail=""):
        global _running
        with _lock:
            it.status, it.error, it.detail, it.pill_text = status, error, detail, None
            _running = None
            _touch()

    try:
        if not it.info.full:
            info = E.fetch_video(it.info.url, _cancel.is_set)
            s.quality = pick_quality(s.quality, info.heights)
        fetched = E.fetch(it.info.url, s, outdir, it.uid, progress, postproc, cut=it.cut, cancelled=_cancel.is_set)
    except E.DownloadCancelled:
        finish("cancelled", detail=CANCELLED)
        return json.dumps({"status": "cancelled"})
    except Exception as ex:
        block = E.block_reason(ex)
        if block:
            finish("ready", detail=f"{block}. Wait a while, then download again.")
            log("warn", "Not downloaded", f"{it.title[:50]}: {block}")
            return json.dumps({"status": "blocked"})
        finish("failed", error=E.clean_error(ex))
        log("error", f"Failed: {it.title[:60]}", E.clean_error(ex))
        return json.dumps({"status": "failed"})
    with _lock:
        it.status, it.detail, it.frac = "processing", "Processing…", 0.0
        _touch()
    try:
        path = E.finish(fetched, name, postproc, cancelled=_cancel.is_set)
    except E.DownloadCancelled:
        finish("cancelled", detail=CANCELLED_PROCESSING)
        return json.dumps({"status": "cancelled"})
    except Exception as ex:
        finish("failed", error=E.clean_error(ex))
        log("error", f"Failed: {it.title[:60]}", E.clean_error(ex))
        return json.dumps({"status": "failed"})
    with _lock:
        it.detail = "Saving…"
        _touch()
    return json.dumps({"status": "done", "path": path, "mime": _mime(path), "audio": s.mode == "Audio only",
                       "seconds": time.time() - started})


def _touch_quiet():
    """Progress: the screen redraws, the queue file isn't rewritten for every step."""
    global _version
    _version += 1


def saved(uid, where, size, uri=""):
    """Kotlin put the file in its folder (MediaStore): the card is done. uri: what Open hands to other apps."""
    global _running
    with _lock:
        it = _find(uid)
        _running = None
        if it is None:
            return
        it.status, it.frac, it.pill_text, it.error = "done", 1.0, None, ""
        it.path = where
        it.uri = uri
        it.detail = f"{os.path.basename(where)} · {E.fmt_bytes(size)}"
        _log.append((time.strftime("%H:%M:%S"), "ok", f"Done: {it.title[:60]}",
                     f"{os.path.basename(where)} · {E.fmt_bytes(size)}"))
        _touch()


def save_failed(uid, message):
    global _running
    with _lock:
        it = _find(uid)
        _running = None
        if it is not None:
            it.status, it.error, it.detail = "failed", f"Couldn't save the file: {message}", ""
            _touch()


def _mime(path):
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    return {"mp4": "video/mp4", "mkv": "video/x-matroska", "webm": "video/webm", "mp3": "audio/mpeg",
            "m4a": "audio/mp4", "opus": "audio/ogg", "ogg": "audio/ogg", "wav": "audio/wav", "flac": "audio/flac",
            "txt": "text/plain", "srt": "application/x-subrip", "gif": "image/gif"}.get(ext, "application/octet-stream")
