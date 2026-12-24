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
import urllib.request
from collections import deque

from ytdown import engine as E
from ytdown import names as N
from ytdown import queue_store as Q
from ytdown.item import (EDITABLE, Item, can_embed_chapters, chapters_toggle, controls_for, fit_site, pick_quality,
                         subtitles_toggle, trim_link)

LOADERS = 6  # threads reading video info (engine.read_raw spaces the reads on each site)
CANCELLED = "Cancelled. Retry continues where it stopped."
CANCELLED_PROCESSING = "Cancelled while it was processed. Retry downloads it again."
LOG_KEEP = 200

_lock = threading.RLock()
_items = []
_version = 0
_store = None
_settings_path = None
_files_dir = None
_dark = True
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
    global _store, _settings_path, _files_dir
    with _lock:
        if _store is not None:
            return len(_items)
        os.makedirs(data_dir, exist_ok=True)
        _settings_path = os.path.join(data_dir, "settings.json")
        _files_dir = os.path.dirname(data_dir)  # (the app's files folder: yt-dlp updates go there)
        _load_settings()
        _load_signins()
        _store = Q.QueueStore(data_dir)
        items = _store.load()
        for it in items:
            if it.settings is None:
                it.settings = defaults_for(it.url).copy()
        _items.extend(items)
        _touch()
    _load([it for it in items if it.status == "fetching"])
    clear_app_updates()  # (a downloaded app update was installed, or is offered again)
    return len(items)


def _load_settings():
    global _defaults_site, _dark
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
    # Menu > Twitter bird and name for X posts (the desktop's View option): Twitter's bird on X cards, and "Twitter"
    # in the texts, instead of X
    E.twitter_name = s.get("x_bird") is True
    _dark = s.get("dark") is not False  # Menu > Dark mode (the desktop's View > Dark mode; on at first)


def _save_settings():
    data = {"site_defaults": {k: {f: v for f, v in st.__dict__.items() if f != "audio_lang"}
                              for k, st in _site_defaults.items()},
            "defaults_site": _defaults_site, "x_bird": E.twitter_name, "dark": _dark}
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
        if kind == "playlist":
            read_playlist(url)
            continue
        if kind == "video_in_playlist":  # (the screen asks: just this video, or choose from the playlist)
            with _lock:
                _asks.append(url)
                _touch()
            continue
        added.append(_new_card(url))
    _load(added)
    return len(urls)


def _new_card(url, title="", channel="", duration=0, video_id="", info=None):
    """A card at the end of the queue (the desktop's add_video). info: already known (a playlist's row)."""
    it = Item(url, title, channel, duration, video_id)
    it.settings = defaults_for(url).copy()
    fit_site(it)
    if info is not None:
        it.info, it.status = info, "ready"
        it.settings.quality = pick_quality(defaults_for(url).quality, info.heights)
        it.filename = E.safe_filename(title)
    with _lock:
        _items.append(it)
        _touch()
    return it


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
        except E.IsPlaylist as pl:  # (a channel, an album, a set: its card goes and the picker opens for it)
            with _lock:
                gone = it in _items and it.status == "fetching"
                if gone:
                    _items.remove(it)
                    _touch()
            if gone:
                read_playlist(pl.url)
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


# ---- test runs from the PC ----------------------------------------------------------------------------------------
def run_test(script, args_json):
    """Runs a test script that adb put in the app's own folder (files/tests: only adb run-as on a debug build can
    write there), as `python script args...`; its output goes to script + ".out", "DONE <code>" ends it."""
    import contextlib
    import runpy
    import sys
    folder = os.path.realpath(os.path.join(os.path.dirname(_settings_path), "..", "tests"))
    path = os.path.realpath(os.path.join(folder, script))
    if not path.startswith(folder + os.sep) or not os.path.isfile(path):
        return f"no such test: {script}"
    args = json.loads(args_json or "[]")
    extra = os.path.join(folder, "ytdown")  # (test helpers the app doesn't carry, as ytdown/testkit.py)
    import ytdown
    if os.path.isdir(extra) and extra not in ytdown.__path__:
        ytdown.__path__.append(extra)

    def work():
        code = 0
        with open(path + ".out", "w", encoding="utf-8", buffering=1) as out, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            old = sys.argv[:]
            sys.argv = [path] + args
            try:
                runpy.run_path(path, run_name="__main__")
            except SystemExit as ex:
                code = ex.code if isinstance(ex.code, int) else (0 if ex.code is None else 1)
            except BaseException:
                import traceback
                traceback.print_exc()
                code = 1
            finally:
                sys.argv = old
            print(f"DONE {code}")

    threading.Thread(target=work, daemon=True, name="test").start()
    return "started"


# ---- playlists (the desktop's read_playlist, PlaylistDialog and "This video is part of a playlist") ---------------
_reading = 0  # playlists being read ("Reading playlist…" on the screen)
_asks = []  # video links with a playlist in them, waiting for "Just this video" / "Choose from playlist"
_lists = {}  # id -> Playlist read and waiting in the picker (the oldest is shown)
_list_next = 0


def read_playlist(url):
    global _reading
    with _lock:
        _reading += 1
        _touch()
    log("info", "Reading playlist…", url)
    threading.Thread(target=_read_playlist, args=(url,), daemon=True, name="playlist").start()


def _read_playlist(url):
    global _reading, _list_next
    try:
        pl = E.fetch_playlist(url)
    except Exception as ex:
        with _lock:
            _reading -= 1
            _log.append((time.strftime("%H:%M:%S"), "error", "Couldn't read playlist", E.clean_error(ex)))
            _touch()
        return
    bad = len(pl.entries) - len(pl.available)
    with _lock:
        _reading -= 1
        _list_next += 1
        _lists[str(_list_next)] = pl
        now = time.strftime("%H:%M:%S")
        _log.append((now, "info", f"Playlist: {pl.title[:60]}",
                     f"{len(pl.entries)} videos" + (f", {bad} unavailable" if bad else "")))
        if getattr(pl, "note", ""):  # (what the list is missing: a long Spotify playlist's rest, say)
            _log.append((now, "warn", f"Playlist: {pl.title[:60]}", pl.note))
        _touch()


def answer_playlist_question(url, choice):
    """"This video is part of a playlist": choice "video", "playlist" or "" (Cancel)."""
    with _lock:
        if url not in _asks:
            return
        _asks.remove(url)
        _touch()
    if choice == "video":
        _load([_new_card(E.video_url(url))])
    elif choice == "playlist":
        read_playlist(E.playlist_url(url))


def playlist(list_id):
    """What Choose videos shows for a read playlist, as JSON ("" when it's gone)."""
    with _lock:
        pl = _lists.get(list_id)
    if pl is None:
        return ""
    bad = [e for e in pl.entries if e.unavailable]
    cut = len(pl.entries) == E.PLAYLIST_MAX and not all(e.youtube for e in pl.entries)
    meta = " · ".join(m for m in (pl.channel, f"Showing the first {E.PLAYLIST_MAX} videos" if cut
                                  else f"{len(pl.entries)} videos") if m)
    kinds = {}
    for e in bad:
        kinds[e.unavailable] = kinds.get(e.unavailable, 0) + 1
    detail = ", ".join(f"{n} {k.lower()}" for k, n in sorted(kinds.items(), key=lambda kv: -kv[1]))
    rows = []
    for e in pl.entries:
        title = e.title.strip("[]") if e.unavailable and e.title.startswith("[") else e.title
        line = " · ".join(v for v in (E.fmt_duration(e.duration), e.channel) if v)
        rows.append([e.index, title or e.video_id or e.url, line, e.unavailable, e.url or "",
                     "" if e.unavailable else ("episode:" + e.url if e.poster_episode else e.thumb_url or "")])
    return json.dumps({"id": list_id, "title": pl.title, "meta": meta,
                       "bad": f"{len(bad)} can't be downloaded ({detail})" if bad else "",
                       "available": len(pl.available), "rows": rows})


def episode_poster(url):
    if not E.extractors.TodoAnimeIE.suitable(url):
        return ""
    return E.read_raw(url).get("thumbnail") or ""


def add_entries(list_id, indexes_json):
    """Add n videos: the ticked rows become cards (the desktop's _add_entries)."""
    with _lock:
        pl = _lists.pop(list_id, None)
        _touch()
    if pl is None:
        return
    chosen = set(json.loads(indexes_json))
    entries = [e for e in pl.entries if not e.unavailable and e.index in chosen]
    loads = []
    for e in entries:
        # (a list that only gives ids, as Dailymotion's: the card is read, so it shows the real title)
        info = E.light_info(e) if e.title and e.title != e.video_id and E.classify_link(e.url) == "video" else None
        it = _new_card(e.url, e.title, e.channel, e.duration, e.video_id, info=info)
        if info is None:
            loads.append(it)
    _load(loads)
    if entries:
        log("ok", f"Added {len(entries)} video{'s' if len(entries) != 1 else ''} from the playlist")


def drop_playlist(list_id):
    """Cancel in Choose videos."""
    with _lock:
        _lists.pop(list_id, None)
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
            # playlists: how many are being read, the first video link to ask about, the first list to choose from
            "reading": _reading, "ask": _asks[0] if _asks else "",
            "picker": min(_lists, key=int) if _lists else "",
            "x_bird": E.twitter_name, "dark": _dark,
            # Update yt-dlp: whether it's checking or downloading, and its latest question (asked once per number)
            "updating": _update["busy"], "update_ask": _update["ask"] or "",
            "update_progress": _update["progress"] or [], "update_checking": _update["checking"],
        })


def set_x_bird(on):
    """Menu > Twitter bird and name for X posts was toggled."""
    with _lock:
        E.twitter_name = bool(on)
        _save_settings()
        _touch()  # (the cards' badges and texts)


# ---- Menu > How to use and About (the desktop's Help > How to use and About, with the phone's words) --------------
# {X}: X's name as the app shows it (Twitter with Menu > Twitter bird and name for X posts)
GUIDE = [
    ("Getting started", [
        "Paste a link in the box at the top and press Add. A video, a playlist, a channel, or several links at once "
        "all work. Paste adds whatever is on the clipboard.",
        "Or share a video from another app: pick YouTube Downloader in its Share list.",
        "Each video gets a card in the queue. Tap a card to change what you like, then press Download all.",
        "The small tile at the top left of a card's picture shows where the video is from: YouTube, {X}, Instagram, "
        "TikTok, SoundCloud, Spotify and the other sites below. Menu > Twitter bird and name for X posts shows the "
        "blue bird, and says Twitter in the app, instead of the X.",
    ]),
    ("Other sites", [
        "Links from TikTok, Facebook, Threads, SoundCloud, Twitch (videos and clips), Dailymotion, Niconico, Iwara, "
        "Pornhub, "
        "XVideos, XNXX, xHamster, RedTube, YouPorn, SpankBang, Eporner, TNAFlix, Txxx, Rule34Video and PeekVids work "
        "like YouTube's, and so do most other video sites (whatever yt-dlp knows).",
        "A channel, a user's page, a SoundCloud set or a Twitch videos page opens Choose videos, as a YouTube "
        "playlist does.",
        "SoundCloud has only sound: its cards are always Audio only.",
        "TikTok, Facebook, SoundCloud, Spotify and Other sites have their own defaults (the site at the top of "
        "Defaults). Sites that have neither chapters nor subtitles show neither row.",
    ]),
    ("Spotify", [
        "Paste or share a Spotify track, album, playlist or artist link (open.spotify.com/…, or a spotify: link). An "
        "album, a playlist or an artist (their popular tracks) opens Choose videos.",
        "Spotify's own sound is copy-protected, so the app finds the same recording on YouTube: an upload with the "
        "track's title and artist, about as long, and not a cover, live, remix, sped-up or instrumental version "
        "unless the track is one. Its card says what Spotify calls it.",
        "The file's tags (title, artist, album, track number, year) and cover come from Spotify; the YouTube upload it "
        "was taken from, and the Spotify link, are in its comment. Long press > Open in browser shows the track.",
        "Spotify's defaults start as Audio only. Video + audio takes the YouTube video of the song.",
    ]),
    ("{X} and Instagram", [
        "Paste or share the link of a post (x.com/…/status/…, twitter.com, instagram.com/p/… or /reel/…). A post "
        "with several videos gets a card for each. Photos aren't downloaded, only videos.",
        "Posts have no title, so the name is the account's name and the first words of the text.",
        "Their cards have no Chapters or Subtitles rows: these sites have neither. Cut, the formats, audio only and "
        "the thumbnail work as for YouTube.",
        "{X} GIFs are short videos without sound: their cards are always Video only.",
    ]),
    ("Sign-ins", [
        "Instagram shows most posts, and {X}, TikTok, Facebook, Threads, Twitch and Niconico some (age-restricted, "
        "private, "
        "subscribers only), only to people who are signed in. Menu > Sign-ins opens each site's own sign-in page "
        "inside the app; tap Done when you're signed in. A sign-in is used for that site only, never for YouTube.",
        "Signing in with Google or Apple doesn't work inside the app (they refuse pages inside apps): use the site's "
        "own password, or a cookies.txt file exported from a browser (Choose… on the same screen).",
        "Many downloads from one account in a short time can get the account limited: a second account is safer for "
        "long lists.",
    ]),
    ("Each video's settings", [
        "Tap a card to open its settings. File name: type the name. A file with the same name already in the folder "
        "is never overwritten: the new one gets a number.",
        "Mode: Video + audio, Video only (no sound), Audio only, or Chapters only: nothing is downloaded, only the "
        "video's chapter list is saved, in the format chosen: a YouTube-style list (0:00 Intro), a CUE sheet, "
        "Matroska XML or OGM for MKVToolNix, FFmpeg metadata, WebVTT or JSON.",
        "Chapters: the video's chapters in the file, so players can jump between them, and/or a chapters file next "
        "to it with the same name, in any of the formats above. With a cut, only the chapters in it are kept, timed "
        "from the cut's start.",
        "Subtitles: tick the languages you want, in the video as tracks the player can switch on (MP4, MKV, WebM), "
        "and/or as files next to it (name.es.srt), in SRT, WebVTT or ASS. Audio gets files only. Only subtitles the "
        "creator uploaded are offered: YouTube's automatic ones are never downloaded. With a cut, the subtitles are "
        "cut too.",
        "Quality: only the resolutions the video really has, named like the sites do: an upright reel or short of "
        "720x1280 is 720p. Format: MP4 · H.264 plays everywhere; MKV and WebM keep the highest quality. For audio: "
        "MP3, M4A, Opus, WAV or FLAC.",
        "Cover (audio only): the video thumbnail as cover art, so players show a picture. 16:9 cuts off black bars, "
        "Square also crops to the middle, and Original keeps the site's picture as it is.",
        "Thumbnail: long press a card > Choose custom thumbnail… to use your own picture instead of the site's. "
        "It's put in the file, for video as well as audio; WebM and WAV can't hold one.",
        "Audio language: for videos with dubbed tracks, the language to keep.",
        "Defaults (at the top) are used for new videos. YouTube, {X}, Instagram, TikTok, Facebook, SoundCloud and "
        "Spotify each have their own, and Other sites have one set together: choose at its top. Apply to … videos in "
        "queue copies them onto those cards.",
    ]),
    ("Playlists", [
        "A playlist opens Choose videos, where you tick the videos you want. Filter by title, or show only available "
        "or only unavailable videos.",
        "Private, deleted and members-only videos can't be downloaded.",
    ]),
    ("Cutting the start and end", [
        "Tap a card > Cut. Drag the two handles on the timeline, or type exact times (1:02:15.250).",
        "Play plays from the playhead and stops at the end marker; Play under Start or End plays from there. The loop "
        "button repeats: after the end marker, it plays again from the start marker. Mark puts the start or end at "
        "the playhead; the arrows step one frame.",
        "Whole video, Around start and Around end zoom the timeline; drag below the track to scroll it, and tap the "
        "strip at the top to jump there. Trim silence finds where the sound begins and ends.",
        "Exact starts on the exact frame but re-encodes the video (slow for long videos). Fast doesn't re-encode, so "
        "it's quick, but the video starts at the keyframe before your start.",
    ]),
    ("Downloading", [
        "Download all runs the queue one video at a time, also with the screen off or the app closed: a notification "
        "shows the progress and has Cancel. Cancel stops; Retry continues where it stopped.",
        "The download button on a card (or long press > Download now) downloads just that video. While other videos "
        "are downloading it goes next.",
        "The icons on a card's picture show what's saved: film and note (video with sound), film (no sound), a note "
        "(audio only), or a list (chapters only).",
        "Videos go to Download/YouTubeDownloader and audio to Music/YouTubeDownloader. Finished cards have Open and "
        "the folder button.",
        "Long press a card for Copy link, Copy title, Copy channel and Open in browser.",
        "Closing the app keeps the videos still to download, with their names, settings and cuts.",
        "Pull up the bar at the bottom for Activity: what the app did, with Copy and Clear.",
    ]),
    ("When downloads stop working", [
        "YouTube changes often, and yt-dlp (the part that talks to the sites) is updated to keep up. Use Menu > Update "
        "yt-dlp.",
        "\"Sign in to confirm you're not a bot\" means YouTube is limiting this network for a while, usually after "
        "many requests. That site's videos wait by themselves then (the other sites' go on); wait a while before "
        "going on. Videos that couldn't be read because of it, or while the internet was down, say Not loaded: use "
        "Retry on the card, or Menu > Retry failed.",
        "When YouTube holds back a video's formats, the app reads it again and solves YouTube's JavaScript checks with "
        "the QuickJS built into it.",
    ]),
]


def guide():
    """How to use: JSON [[heading, [paragraph, ...]], ...]."""
    x = E.site_name("x")
    return json.dumps([[h.replace("{X}", x), [p.replace("{X}", x) for p in ps]] for h, ps in GUIDE])


def about(app_version):
    """About: JSON [title, text] (the desktop's About, with the phone's parts)."""
    import yt_dlp

    import ytd_android

    where = os.path.dirname(os.path.dirname(yt_dlp.__file__))
    source = ("updated in the app" if os.path.basename(where) == ytd_android.UPDATED else "came with the app")
    return json.dumps([f"YouTube Downloader v{app_version}",
                       f"Downloads videos from YouTube, {'Twitter (X)' if E.twitter_name else 'X (Twitter)'}, "
                       "Instagram, TikTok, Facebook, SoundCloud, Twitch, Dailymotion, Niconico and other sites, and "
                       "Spotify tracks (found on YouTube).\n\n"
                       f"yt-dlp {yt_dlp.version.__version__}  ({source})\n"
                       f"ffmpeg: {'built in' if E.find_ffmpeg() else 'not found'}\n"
                       f"QuickJS: {'built in, used when YouTube needs it' if E.find_quickjs() else 'not found'}\n\n"
                       "When downloads stop working, use Menu > Update yt-dlp."])


def set_dark(on):
    """Menu > Dark mode was toggled (the desktop's View > Dark mode)."""
    global _dark
    with _lock:
        _dark = bool(on)
        _save_settings()
        _touch_quiet()


# ---- Menu > Update yt-dlp (the desktop's Help > Update yt-dlp, same words) ----------------------------------------
# The check and the download run on their own threads; their questions reach the screen in state() as
# [number, title, text, keep, go, action]: action "" (only OK), "download:<version>" or "restart".
# progress: [what, fraction 0..1, "12.3 MB of 66.0 MB"] while an update downloads (the main screen's bar), else None
_update = {"busy": False, "ask": None, "n": 0, "progress": None, "checking": "", "since": 0.0}


def _checking(text):
    """The "Checking…" box on the screen while a check the user asked for runs ("" takes it away, once it has been
    up long enough to be seen: a quick answer would only flash it)."""
    if not text and _update["checking"]:
        time.sleep(max(0.0, 0.7 - (time.monotonic() - _update["since"])))
    with _lock:
        _update["checking"] = text
        _update["since"] = time.monotonic()
        _touch_quiet()


def _update_progress(what=None, frac=0.0, detail=""):
    """The update download's row on the main screen (what=None: gone). Only the screen redraws (no queue save)."""
    with _lock:
        _update["progress"] = [what, max(0.0, min(1.0, float(frac))), detail] if what else None
        _touch_quiet()


def _check_failure(ex):
    """What to say when GitHub couldn't be asked (the details stay in Activity)."""
    return f"GitHub couldn't be reached. Check the connection and try again.\n\n{ex}"


def _update_ask(title, text, keep, go, action=""):
    with _lock:
        _update["n"] += 1
        _update["ask"] = [_update["n"], title, text, keep, go, action]
        _touch_quiet()


def _downloading():
    return any(it.status in ("queued", "downloading", "processing") for it in _items)


def update_ytdlp():
    """Menu > Update yt-dlp…: ask GitHub for the newest release."""
    import yt_dlp
    from ytdown import ytdlp_loader as L

    with _lock:
        if _update["busy"]:
            return
        _update["busy"] = True
        _touch_quiet()
    current = yt_dlp.version.__version__
    log("info", "Checking for a newer yt-dlp…", f"installed: {current}")
    _checking("Checking for a newer yt-dlp…")

    def work():
        try:
            latest = L.latest_version()
        except Exception as ex:
            log("error", "Couldn't check for updates", str(ex))
            _checking("")
            _update_ask("Couldn't check for updates", _check_failure(ex), "", "OK")
            return
        finally:
            _checking("")
            with _lock:
                _update["busy"] = False
                _touch_quiet()
        if L.version_key(latest) <= L.version_key(current):
            log("ok", "yt-dlp is up to date", current)
            _update_ask("yt-dlp is up to date", f"You have the newest version ({current}).", "", "OK")
        else:
            _update_ask("Update yt-dlp?", f"Version {latest} is available (you have {current}). It's downloaded from "
                        "the official yt-dlp releases on GitHub and checked before it's used. The app restarts to "
                        "switch to it.", "Not now", "Update", f"download:{latest}")
    threading.Thread(target=work, name="ytdlp-check", daemon=True).start()


def ytdlp_download(latest):
    """The Update answer: download the release, checked against its SHA-256 list. It's used from the next start
    (ytd_android.pick_ytdlp)."""
    from ytdown import ytdlp_loader as L

    import ytd_android

    with _lock:
        if _update["busy"]:
            return
        _update["busy"] = True
        _touch_quiet()
    target = os.path.join(_files_dir, ytd_android.UPDATED + ".new")
    log("info", f"Downloading yt-dlp {latest}…")

    def work():
        last, shown = [0.0], [0.0]

        def progress(f):
            now = time.time()
            if now - shown[0] >= 0.25 or f >= 1:  # (the bar: four steps a second at most)
                shown[0] = now
                _update_progress(f"Downloading yt-dlp {latest}", f)
            if f - last[0] >= 0.25:
                last[0] = f
                log("info", f"Downloading yt-dlp… {f * 100:.0f}%")
        _update_progress(f"Downloading yt-dlp {latest}", 0.0)
        try:
            L.download(target, progress)
        except Exception as ex:
            log("error", "yt-dlp update failed", str(ex))
            return
        finally:
            with _lock:
                _update["busy"] = False
                _update["progress"] = None
                _touch_quiet()
        log("ok", f"yt-dlp {latest} is ready", "it's used after a restart")
        stops = (" The video being downloaded now stops: Download all continues it after the restart."
                 if _downloading() else "")
        _update_ask("Restart to finish", f"yt-dlp {latest} is downloaded. Restart the app now to use it? The queue "
                    f"is kept.{stops}", "Later", "Restart now", "restart")
    threading.Thread(target=work, name="ytdlp-download", daemon=True).start()


# ---- Menu > Check for app updates (Android only: the desktop has no such check) ------------------------------------
# The Android app's releases are on the same GitHub page as the desktop's, tagged android-v<version>, with the APK
# as their file. The check reads them (also once a day at start, quietly), offers the newest, downloads it to
# files/updates (checked against the size and SHA-256 GitHub gives) and Kotlin hands it to Android's installer.
APP_RELEASES = "https://api.github.com/repos/Danny-06/YouTubeDownloader/releases?per_page=50"
APP_TAG = "android-v"


def _updates_dir():
    return os.path.join(_files_dir, "updates")


def _releases_url():
    """GitHub, or for tests a local address in files/tests/releases_url (only debug builds can put a file there)."""
    try:
        with open(os.path.join(_files_dir, "tests", "releases_url"), encoding="utf-8") as f:
            return f.read().strip() or APP_RELEASES
    except OSError:
        return APP_RELEASES


def newest_app_release(releases):
    """The newest Android release with an APK, from GitHub's release list: (version, apk asset) or None."""
    from ytdown import ytdlp_loader as L

    best = None
    for r in releases if isinstance(releases, list) else []:
        tag = str(r.get("tag_name") or "")
        if r.get("draft") or r.get("prerelease") or not tag.startswith(APP_TAG):
            continue
        apk = next((a for a in r.get("assets") or [] if str(a.get("name", "")).endswith(".apk")), None)
        version = tag[len(APP_TAG):]
        if apk and (best is None or L.version_key(version) > L.version_key(best[0])):
            best = (version, apk)
    return best


def clear_app_updates():
    """At start: a downloaded APK isn't needed anymore (installed, or Later: the check offers it again)."""
    import shutil

    if _files_dir:
        shutil.rmtree(_updates_dir(), ignore_errors=True)


def check_app_update(current, quiet=False):
    """Check for app updates…: ask GitHub for a newer Android release than `current` (the app's versionName).
    quiet (the daily check at start): say nothing when there's none or the check fails."""
    from ytdown import ytdlp_loader as L

    if str(current).endswith("-test") and _releases_url() == APP_RELEASES:
        # A test build is its own app beside the released one (app.ytdown.debug): a release's APK would install or
        # update that other app, never this one. (With files/tests/releases_url the check still runs: that's how
        # the update screens are tried.)
        if not quiet:
            log("info", "Test builds aren't updated from the releases", f"installed: {current}")
            _update_ask("This is a test build", f"You have {current}. Test builds are a separate app, so the app's "
                        "releases don't update them: a release would install or update the released app beside "
                        "this one. Use Check for app updates in the released app.", "", "OK")
        return
    with _lock:
        if _update["busy"]:
            return
        _update["busy"] = True
        _touch_quiet()
    if not quiet:
        log("info", "Checking for a newer version of the app…", f"installed: {current}")
        _checking("Checking for app updates…")

    def work():
        try:
            req = urllib.request.Request(_releases_url(), headers={"User-Agent": "YouTubeDownloader-app",
                                                                   "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                found = newest_app_release(json.load(r))
        except Exception as ex:
            if not quiet:
                log("error", "Couldn't check for updates", str(ex))
                _checking("")
                _update_ask("Couldn't check for updates", _check_failure(ex), "", "OK")
            return
        finally:
            _checking("")
            with _lock:
                _update["busy"] = False
                _touch_quiet()
        if found and L.version_key(found[0]) > L.version_key(current):
            version, apk = found
            _app_update["apk"] = apk
            log("info", f"YouTube Downloader {version} is available", f"installed: {current}")
            size = f" ({E.fmt_bytes(apk['size'])})" if apk.get("size") else ""  # (as the download's bar counts it)
            _update_ask("Update the app?", f"Version {version} is available (you have {current}). It's downloaded from "
                        f"the app's releases on GitHub{size} and Android asks you to confirm the update. The "
                        "queue, settings and sign-ins are kept.", "Not now", "Update", f"app:{version}")
        elif not quiet:
            log("ok", "The app is up to date", current)
            _update_ask("The app is up to date", f"You have the newest version ({current}).", "", "OK")
    threading.Thread(target=work, name="app-check", daemon=True).start()


_app_update = {"apk": None}


def download_app_update(version):
    """The Update answer: download the APK, checked against GitHub's size and SHA-256; then the question that
    hands it to Android's installer."""
    import hashlib

    apk = _app_update["apk"]
    with _lock:
        if _update["busy"] or not apk:
            return
        _update["busy"] = True
        _touch_quiet()
    os.makedirs(_updates_dir(), exist_ok=True)
    target = os.path.join(_updates_dir(), f"YouTubeDownloader-{version}.apk")
    log("info", f"Downloading YouTube Downloader {version}…")

    def work():
        tmp = target + ".part"
        what = f"Downloading app update {version}"
        try:
            req = urllib.request.Request(apk["browser_download_url"], headers={"User-Agent": "YouTubeDownloader-app"})
            h, got, last, shown = hashlib.sha256(), 0, 0.0, 0.0
            total = int(apk.get("size") or 0)
            _update_progress(what, 0.0, f"0 B of {E.fmt_bytes(total)}" if total else "")
            with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
                while True:
                    chunk = r.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    got += len(chunk)
                    now = time.time()
                    if now - shown >= 0.25:  # (the bar: four steps a second at most)
                        shown = now
                        _update_progress(what, got / total if total else 0.0,
                                         f"{E.fmt_bytes(got)} of {E.fmt_bytes(total)}" if total else E.fmt_bytes(got))
                    if total and got / total - last >= 0.25:
                        last = got / total
                        log("info", f"Downloading YouTube Downloader… {last * 100:.0f}%")
            digest = str(apk.get("digest") or "")
            if total and got != total:
                raise RuntimeError(f"the download stopped early ({got} of {total} bytes)")
            if digest.startswith("sha256:") and digest[7:].lower() != h.hexdigest():
                raise RuntimeError("the download didn't match its checksum, so it wasn't used")
            os.replace(tmp, target)
        except Exception as ex:
            try:
                os.remove(tmp)
            except OSError:
                pass
            log("error", "App update failed", str(ex))
            return
        finally:
            with _lock:
                _update["busy"] = False
                _update["progress"] = None
                _touch_quiet()
        log("ok", f"YouTube Downloader {version} is downloaded", "Android asks to confirm the update")
        stops = (" The video being downloaded now stops: Download all continues it after the update."
                 if _downloading() else "")
        _update_ask("Install the update?", f"YouTube Downloader {version} is downloaded. Android asks you to confirm "
                    f"it; the app closes while it updates. The queue, settings and sign-ins are kept.{stops}", "Later",
                    "Install", f"install:{target}")
    threading.Thread(target=work, name="app-download", daemon=True).start()


def before_restart(wait=10.0):
    """Restart now: a running download stops as Cancel stops it (kept, continued later) and the queue is saved.
    Waits up to `wait` seconds for it to stop."""
    if _downloading():
        cancel()
        end = time.monotonic() + wait
        while _running and time.monotonic() < end:
            time.sleep(0.1)
    with _lock:
        if _store is not None:
            _store.save(_items)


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
        if it.status in ("ready", "failed", "cancelled", "queued"):
            # (the desktop's download_now: while others download, this one goes next)
            if _running is not None and it.uid != _running:
                if it in _first_up:
                    _first_up.remove(it)
                _first_up.append(it)
                if it.status != "queued" or it.pill_text != "Next":
                    _log.append((time.strftime("%H:%M:%S"), "info", "Downloading next", it.title[:60]))
                it.pill_text = "Next"
            elif it.status != "queued":
                it.pill_text = None
            if it.status != "queued":
                it.status, it.detail, it.error, it.frac = "queued", "", "", 0.0
            _cancel.clear()
            _touch()
        return any(i.status == "queued" for i in _items)


_first_up = []  # cards whose Download was pressed while another downloaded: they go before the rest


def set_thumb(uid, path):
    """Choose custom thumbnail… (path: a picture copied into the app's folder) or back to the site's ("").
    Returns "" or why the picture can't be used."""
    with _lock:
        it = _find(uid)
        if it is None or it.settings is None or it.status not in EDITABLE:
            return "It's downloading already."
    if path:
        try:
            E.check_image(path)
        except E.BadImage:
            return ("This image can't be used: it isn't a picture this app can read. JPG, PNG, WebP, AVIF, BMP, GIF "
                    "and TIFF work.")
    with _lock:
        old = it.settings.thumb
        it.settings.thumb = path
        _log.append((time.strftime("%H:%M:%S"), "info",
                     f"{'Custom thumbnail set' if path else 'Custom thumbnail removed'}: {it.title[:60]}", ""))
        _touch()
    if old and old != path and os.path.dirname(old) == _thumbs_dir():  # (the app's own copy: not kept)
        try:
            os.remove(old)
        except OSError:
            pass
    return ""


def _thumbs_dir():
    return os.path.join(os.path.dirname(_settings_path), "thumbs")


def press_menu(uid):
    """What the long-press sheet offers for a card (the desktop's right-click menu), as JSON."""
    with _lock:
        it = _find(uid)
        if it is None:
            return ""
        running = _running is not None
        rows = []
        if it.info is not None and it.status in ("ready", "failed", "cancelled", "queued"):
            first = bool([i for i in _first_up if i.status == "queued" and i in _items][:1] == [it])
            if not (it.status == "queued" and (first or not running)):
                rows.append(["download", "Download next" if running else "Download now"])
        title = (it.info.title if it.info else "") or it.title
        channel = (it.info.channel if it.info else "") or it.channel
        rows.append(["copy_link", "Copy link"])
        if title:
            rows.append(["copy_title", "Copy title"])
        if channel:
            rows.append(["copy_channel", "Copy channel"])
        if it.settings is not None and it.info is not None and it.status in EDITABLE:
            rows.append(["thumb", "Choose custom thumbnail…"])
            if it.settings.thumb:
                rows.append(["site_thumb", f"Use {E.site_name(E.site_of(it.url)) or 'the video'}'s thumbnail"])
        if re.match(r"https?://", it.url or "", re.I):
            rows.append(["browser", "Open in browser"])
        if it.status not in ("downloading", "processing"):
            rows.append(["remove", "Remove"])
        meta = " · ".join(m for m in (channel, E.fmt_duration(it.info.duration if it.info else it.duration)) if m)
        return json.dumps({"uid": uid, "title": title or it.url, "meta": meta, "url": it.url, "channel": channel,
                           "thumb": it.thumb_url or "", "site": E.site_of(it.url) or "", "mode": it.settings.mode
                           if it.settings else "", "rows": rows})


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


# ---- the video sheet (a card's own choices: the desktop card's dropdowns, name, Subtitles and Chapters) ----------
LABELS = {"mode": "Mode", "quality": "Max quality", "vformat": "Video format", "aformat": "Audio format",
          "aquality": "Quality", "cover": "Cover", "lang": "Audio language", "chformat": "Chapters format"}


def _pairs(values):
    """A dropdown's values as [value, label] (the desktop gives plain strings or (value, label) pairs)."""
    return [[v[0] if v[0] is not None else "", v[1]] if isinstance(v, (tuple, list)) else [v, v] for v in values]


def sheet(uid):
    """Everything the video sheet shows for one card, as JSON ("" when the card is gone)."""
    with _lock:
        it = _find(uid)
        if it is None or it.settings is None:
            return ""
        s, info = it.settings, it.info
        editable = it.status in EDITABLE and info is not None
        meta = [info.channel if info else it.channel, E.fmt_duration(info.duration if info else it.duration)]
        if info is not None and info.subtitles:
            n = len(info.subtitles)
            meta.append(f"subtitles in {n} language{'s' if n != 1 else ''}")
        if info is not None and info.chapters:
            meta.append(f"{info.chapters} chapter{'s' if info.chapters != 1 else ''}")
        controls = []
        for key, _w, values, current, enabled, _prefix in controls_for(it):
            if key == "cover":  # (a picture of your own needs a file picker: a later step)
                values = [v for v in values if v[0] != "Custom"]
                if current == "Custom":
                    values.append(("Custom", "Custom cover"))
            controls.append({"key": key, "label": LABELS.get(key, key), "values": _pairs(values),
                             "current": current if current is not None else "", "enabled": bool(enabled)})
        subs = subtitles_toggle(it, editable)
        chap = chapters_toggle(it)
        return json.dumps({
            "uid": it.uid, "url": it.url, "site": E.site_of(it.url), "title": it.title or it.url,
            "meta": " · ".join(m for m in meta if m), "thumb": it.thumb_url or "", "status": it.status,
            "mode": s.mode, "filename": it.filename, "ext": E.final_ext(s), "editable": editable,
            "controls": controls, "line": format_line(it),
            "subtitles": {"label": subs[0], "on": subs[1], "enabled": subs[2]} if subs else None,
            "chapters": {"label": chap[0], "on": chap[1], "enabled": chap[2]} if chap else None,
            # (the desktop card's Cut button: the cut's length when there is one)
            "cut": {"label": E.fmt_time(it.cut.length) if it.cut else "Off", "on": it.cut is not None,
                    "enabled": editable} if it.info is not None else None,
            "error": it.error or "", "detail": it.detail or "",
        })


# ---- the cutter (the desktop's CutDialog without its window: picture and sound play in Android's own player) ---
MIN_CUT = 0.5  # (cutter.py) shortest result allowed
_cut = None  # the open Cut screen: {"uid", "src", "audio", "error", "note", "wave", "closed", "lock"}


def _cut_bump(sess):
    sess["v"] = sess.get("v", 0) + 1


def cut_open(uid):
    """Cut the start and end: the video's preview streams are read in the background (cut_state says when)."""
    global _cut
    with _lock:
        it = _find(uid)
        if it is None or it.info is None:
            return ""
    cut_close()
    sess = {"uid": uid, "src": None, "audio": None, "error": "", "note": "Loading video…", "wave": 0,
            "closed": False, "lock": threading.Lock(), "dur": float(it.info.duration or 0), "v": 0}
    _cut = sess
    threading.Thread(target=_cut_load, args=(sess, it), daemon=True, name="cut-source").start()
    return cut_state()


def _cut_load(sess, it):
    from ytdown import media as M
    url = it.info.url
    try:
        # (cancelled when the screen closes: a preview copy being made stops, and its file goes)
        src = M.fetch_source(url, lambda: sess["closed"], getattr(it.settings, "audio_lang", None))
    except Exception as ex:
        if sess["dur"] <= 0:  # the read that just ran may have found the length
            raw = E.cached_read(url)
            sess["dur"] = float(raw.get("duration") or 0) if isinstance(raw, dict) else 0.0
        hint = "\nYou can still type the start and end times." if sess["dur"] > 0 else ""
        sess["error"], sess["note"] = f"Couldn't load the preview: {E.clean_error(ex)}{hint}", ""
        _cut_bump(sess)
        return
    if sess["closed"]:
        src.close()
        return
    if not it.info.full:  # a playlist video: loading the preview told the rest about it (the desktop's _info_known)
        raw = E.cached_read(url)
        if isinstance(raw, dict):
            with _lock:
                it.info = E.video_info(raw, url)
                it.settings.quality = pick_quality(it.settings.quality, it.info.heights)
                _touch()
    if src.duration:
        sess["dur"] = src.duration
    sess["src"] = src
    sess["note"] = "Loading sound…"

    def progress(kind, frac):
        if kind == "download":
            sess["note"] = f"Loading sound…  {frac * 100:.0f}%"
        elif kind in ("waveform", "done"):
            sess["note"] = ""
            sess["wave"] += 1
        elif kind == "error":
            sess["note"] = getattr(sess["audio"], "error", None) or "Couldn't load the sound"
        _cut_bump(sess)
    track = M.AudioTrack(src, lambda f, *a: f(*a), progress)
    sess["audio"] = track
    if track.error:  # (it failed before this line: say why)
        sess["note"] = track.error
    _cut_bump(sess)


def _cut_session(uid):
    sess = _cut
    return sess if sess is not None and sess["uid"] == uid and not sess["closed"] else None


def _play_url(src, url):
    """What Android's player reads: the desktop's local relay for web streams (bounded ranges: quick seeking), or
    the file (a preview copy)."""
    from ytdown import media as M
    if not url:
        return ""
    if not url.startswith("http"):
        return url
    return M.RangeProxy.url_for(url, src.headers, src.relink, src) or url


def cut_state():
    """The open Cut screen's state as JSON ("" when none)."""
    sess = _cut
    if sess is None:
        return ""
    with _lock:
        it = _find(sess["uid"])
        if it is None:
            return ""
        cut, mode, title = it.cut, it.settings.mode, it.title or it.url
    src = sess["src"]
    video = _play_url(src, src.video) if src else ""
    audio = (video if src.audio == src.video else _play_url(src, src.audio)) if src and src.audio else ""
    return json.dumps({
        "uid": sess["uid"], "v": sess["v"], "title": title, "dur": sess["dur"], "fps": src.fps if src else 30.0,
        "video": video, "audio": audio, "aspect": src.aspect if src else 16 / 9, "ready": src is not None,
        "error": sess["error"], "note": sess["note"], "wave": sess["wave"],
        "start": cut.start if cut else 0.0, "end": cut.end if cut else sess["dur"],
        "exact": cut.exact if cut else True, "has_cut": cut is not None, "audio_only": mode == "Audio only",
    })


def cut_peaks(uid, t0, t1, columns):
    """The waveform: a peak (0..1, -1 not loaded yet) for each of `columns` columns over t0..t1, as JSON."""
    sess = _cut_session(uid)
    audio = sess and sess["audio"]
    if not audio:
        return "[]"
    return json.dumps([-1 if p is None else round(p, 3) for p in audio.column_peaks(t0, t1, int(columns))])


def cut_tile(uid, t, w, h):
    """A filmstrip picture for time t, as JSON ("" when none: not yet or not at all):
    - YouTube's storyboard: {path, cols, rows, k, last, tw, th}: the sprite sheet's file and which tile of it (Android
      decodes the sheets: they're WebP, which the app's Pillow can't read; media.Storyboard.frame says how to crop);
    - other sites: {path}: a keyframe through ffmpeg, as a JPEG of about w x h."""
    from PIL import Image

    from ytdown import media as M
    sess = _cut_session(uid)
    src = sess and sess["src"]
    if not src:
        return ""
    sb = src.storyboard
    folder = os.path.join(os.path.dirname(_settings_path), "..", "..", "cache", "tiles", sess["uid"])
    try:
        os.makedirs(folder, exist_ok=True)
        if sb is not None:
            i, k = sb.locate(t)
            path = os.path.join(folder, f"sheet{i}.img")
            with sess["lock"]:  # (one sheet download at a time: they're shared by many tiles)
                if not os.path.isfile(path) and not sess["closed"]:
                    req = urllib.request.Request(sb.sheets[i][2], headers={"User-Agent": sb.headers.get(
                        "User-Agent", "Mozilla/5.0")})
                    with urllib.request.urlopen(req, timeout=15) as r:
                        data = r.read()
                    with open(path + ".part", "wb") as f:
                        f.write(data)
                    os.replace(path + ".part", path)
            if not os.path.isfile(path):
                return ""
            return json.dumps({"path": path, "cols": sb.cols, "rows": sb.rows, "k": k,
                               "last": i == len(sb.sheets) - 1, "tw": sb.tile[0], "th": sb.tile[1]})
        path = os.path.join(folder, f"kf{round(t, 1)}-{w}x{h}.jpg")
        if not os.path.isfile(path):
            img = M.grab_frame(src, t, (int(w) * 2, int(h) * 2), keyframe=True)
            if img is None or sess["closed"]:
                return ""
            img = img.convert("RGB").resize((int(w), int(h)), Image.LANCZOS)
            img.save(path + ".part", "JPEG", quality=80)
            os.replace(path + ".part", path)
        return json.dumps({"path": path})
    except Exception:
        return ""


def cut_find_sound(uid):
    """Trim silence: [first, last] time with sound, or "" (no sound found / the waveform isn't loaded)."""
    sess = _cut_session(uid)
    audio = sess and sess["audio"]
    found = audio.find_sound() if audio else None
    return json.dumps(list(found)) if found else ""


def cut_typed(which, text, start, end, dur):
    """A typed Start or End time, with the desktop's rules (cutter._check_typed / _typed): JSON {start, end} or
    {error}. The other end moves along when needed, so the cut keeps its length."""
    t = E.parse_time(text)
    ok = t is not None and (0 <= t <= dur - MIN_CUT + 1e-6 if which == "start" else MIN_CUT - 1e-6 <= t <= dur + 1e-6)
    if not ok:
        if t is None:
            msg = "Type a time like 1:23.5 or 1:02:03"
        elif which == "start":
            msg = f"The start must be at least {MIN_CUT:g} s before the end of the video"
        else:
            msg = f"The end must be at least {MIN_CUT:g} s into the video and at most {E.fmt_time(dur, True)}"
        return json.dumps({"error": msg})
    length = max(MIN_CUT, end - start)
    if which == "start":
        start = t
        if end < start + MIN_CUT:
            end = min(dur, start + length)
            start = max(0.0, min(start, end - MIN_CUT))
    else:
        end = t
        if start > end - MIN_CUT:
            start = max(0.0, end - length)
            end = min(dur, max(end, start + MIN_CUT))
    return json.dumps({"start": start, "end": end})


def fmt_time(seconds, ms):
    return E.fmt_time(seconds, bool(ms))


def cut_save(uid, start, end, exact):
    """Save cut (the whole video = no cut) or Remove cut (start < 0). Returns "" or why it didn't change."""
    with _lock:
        it = _find(uid)
        if it is None or it.status not in EDITABLE:
            if it is not None:
                _log.append((time.strftime("%H:%M:%S"), "warn", f"Cut not changed: {it.title[:60]}",
                             "It's downloading already."))
                _touch()
            return "It's downloading already."
        dur = (_cut["dur"] if _cut is not None and _cut["uid"] == uid else 0) or float(it.info.duration or 0)
        whole = start < 0 or (start <= 0.0005 and end >= dur - 0.0005)
        cut = None if whole else E.Cut(round(start, 3), round(end, 3), bool(exact))
        had = it.cut
        it.cut = cut
        if cut is None:
            if had is not None:
                _log.append((time.strftime("%H:%M:%S"), "info", f"Cut removed: {it.title[:60]}", ""))
        else:
            _log.append((time.strftime("%H:%M:%S"), "info", f"Cut set: {it.title[:60]}", cut.describe()))
        _touch()
    return ""


def cut_close():
    """The Cut screen closed: its streams, sound file and filmstrip pictures go."""
    global _cut
    sess, _cut = _cut, None
    if sess is None:
        return
    sess["closed"] = True
    for part in (sess["audio"], sess["src"]):
        if part is not None:
            part.close()
    import shutil
    shutil.rmtree(os.path.join(os.path.dirname(_settings_path), "..", "..", "cache", "tiles", sess["uid"]),
                  ignore_errors=True)


def _edit(uid):
    """The card, if its choices may still change (not once its download started: the desktop's can_edit)."""
    it = _find(uid)
    if it is None or it.settings is None or it.info is None or it.status not in EDITABLE:
        return None
    return it


def set_choice(uid, key, value):
    """One of the sheet's dropdowns (the desktop card's _choose). Returns the sheet again."""
    with _lock:
        it = _edit(uid)
        if it is not None:
            s = it.settings
            if key == "mode":
                s.mode = value
            elif key == "quality":
                s.quality = value
            elif key == "vformat":
                s.video_format = value
            elif key == "aquality":
                s.audio_quality = value
            elif key == "aformat":
                s.audio_format = value
            elif key == "cover" and value != "Custom":
                s.cover, s.thumb = value, ""
            elif key == "lang":
                tracks = it.info.audio_tracks
                code = value or None
                s.audio_lang = None if code == tracks[0][0] else code
            elif key == "chformat":
                s.chapters_format = value
            _touch()
    return sheet(uid)


def set_filename(uid, name):
    """The sheet's File name box (checked and fixed when it's saved, as on the desktop)."""
    with _lock:
        it = _edit(uid)
        if it is not None and name != it.filename:
            it.filename = name
            _touch()


def subtitles_state(uid):
    """The Subtitles sheet (the desktop's SubtitlesDialog for a card), as JSON."""
    with _lock:
        it = _edit(uid)
        if it is None:
            return ""
        s, languages = it.settings, it.info.subtitles
        prefs = languages is None  # (from a playlist, not read yet: the ticked ones are taken if it has them)
        if prefs:
            ticked = set(s.subs_prefs or [])
            known = dict(E.COMMON_LANGUAGES)
            rows = list(E.COMMON_LANGUAGES) + sorted(((c, c) for c in ticked if c not in known), key=lambda r: r[0])
        else:
            ticked = set(E.pick_subtitles(s, [c for c, _ in languages]) if E.wants_subs(s) else
                         (s.subs_langs or E.pick_subtitles(E.Settings(subs_prefs=s.subs_prefs),
                                                           [c for c, _ in languages])))
            rows = sorted(languages, key=lambda r: r[1].lower())
        audio = s.mode == "Audio only"
        return json.dumps({
            "title": it.title or it.url, "prefs": prefs, "audio": audio,
            "embed": bool(s.subs_embed and not audio), "file": bool(s.subs_file), "format": s.subs_format,
            "formats": _pairs(E.SUBTITLE_FORMATS),
            "rows": [[c, n if n == c else f"{n} ({c})", c in ticked] for c, n in rows],
        })


def set_subtitles(uid, embed, as_file, fmt, codes):
    """The Subtitles sheet's Done (the desktop's SubtitlesDialog._done). codes: JSON list of language codes."""
    with _lock:
        it = _edit(uid)
        if it is not None:
            s = it.settings
            if s.mode != "Audio only":
                s.subs_embed = bool(embed)
            s.subs_file = bool(as_file)
            s.subs_format = fmt if fmt in dict(E.SUBTITLE_FORMATS) else "SRT"
            chosen = [c for c in json.loads(codes) if isinstance(c, str)]
            if it.info.subtitles is None:
                s.subs_prefs, s.subs_langs = chosen, None
            else:
                s.subs_langs = chosen
            _touch()
    return sheet(uid)


def chapters_state(uid):
    """The Chapters sheet (the desktop's Chapters menu): in the file or not, and a chapters file."""
    with _lock:
        it = _edit(uid)
        if it is None:
            return ""
        s = it.settings
        embed = can_embed_chapters(s)
        return json.dumps({
            "title": it.title or it.url, "can_embed": embed, "why_not": "" if embed else
            f"{s.audio_format} can't hold chapters", "inside": bool(s.chapters and embed),
            "file": s.chapters_file or "", "formats": _pairs(E.CHAPTER_FORMATS),
        })


def set_chapters(uid, inside, file_format):
    with _lock:
        it = _edit(uid)
        if it is not None:
            s = it.settings
            if can_embed_chapters(s):
                s.chapters = bool(inside)
            s.chapters_file = file_format if file_format in dict(E.CHAPTER_FORMATS) else ""
            _touch()
    return sheet(uid)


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
            "audio_qualities": list(E.AUDIO_QUALITIES), "chapter_formats": _pairs(E.CHAPTER_FORMATS),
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
        _first_up[:] = [i for i in _first_up if i.status == "queued" and i in _items]
        it = _first_up[0] if _first_up else next((i for i in _items if i.status == "queued"), None)
        if it in _first_up:
            _first_up.remove(it)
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
        it.notes = list(fetched.notes or [])  # (what went wrong with the subtitles: shown once it's saved)
        _touch()
    # the files saved next to it (name.en.srt, name.cue: engine.finish names them after the file)
    stem = os.path.splitext(os.path.basename(path))[0] + "."
    extras = sorted(os.path.join(outdir, f) for f in os.listdir(outdir)
                    if f.startswith(stem) and os.path.join(outdir, f) != path and os.path.isfile(os.path.join(outdir, f)))
    return json.dumps({"status": "done", "path": path, "mime": _mime(path), "audio": s.mode == "Audio only",
                       "extras": [[p, _mime(p)] for p in extras], "seconds": time.time() - started})


def _touch_quiet():
    """Progress: the screen redraws, the queue file isn't rewritten for every step."""
    global _version
    _version += 1


def saved(uid, where, size, uri="", extras=0):
    """Kotlin put the file in its folder (MediaStore): the card is done. uri: what Open hands to other apps;
    extras: how many files went next to it (subtitles, chapters)."""
    global _running
    with _lock:
        it = _find(uid)
        _running = None
        if it is None:
            return
        it.status, it.frac, it.pill_text, it.error = "done", 1.0, None, ""
        it.path = where
        it.uri = uri
        more = f" + {extras} file{'s' if extras != 1 else ''}" if extras else ""
        notes = getattr(it, "notes", None) or []
        it.detail = f"{os.path.basename(where)} · {E.fmt_bytes(size)}{more}"
        _log.append((time.strftime("%H:%M:%S"), "ok", f"Done: {it.title[:60]}", it.detail))
        if notes:  # (the desktop's words)
            it.detail += f" · ⚠ without {', '.join(n.split(':')[0].upper() for n in notes)} subtitles (see Activity)"
            for n in notes:
                lang, _, why = n.partition(": ")
                _log.append((time.strftime("%H:%M:%S"), "warn", f"No {lang} subtitles: {it.title[:50]}", why))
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
            "txt": "text/plain", "srt": "application/x-subrip", "vtt": "text/vtt", "ass": "text/plain",
            "cue": "text/plain", "xml": "text/xml", "ffmetadata": "text/plain", "gif": "image/gif"}.get(
        ext, "application/octet-stream")


# ---- sign-ins: each site signs in on its own page inside the app (a phone has no browser whose sign-ins could be
# read); the cookies the page got go to a cookies.txt per site, which yt-dlp gets for that site only
# (engine.site_logins). A cookies.txt file can still be chosen: it's used for the sites without their own sign-in.
# Iwara isn't offered: yt-dlp signs in there with a user name and password, never with cookies.
# key: (sign-in page, hosts whose cookies are kept, the cookies that say the page is signed in)
SIGNIN_SITES = {
    "instagram": ("https://www.instagram.com/accounts/login/", ("instagram.com",), ("sessionid",)),
    "x": ("https://x.com/i/flow/login", ("x.com", "twitter.com"), ("auth_token",)),
    "tiktok": ("https://www.tiktok.com/login", ("tiktok.com",), ("sid_tt", "sessionid")),
    "facebook": ("https://www.facebook.com/login/", ("facebook.com",), ("c_user",)),
    "threads": ("https://www.threads.com/login", ("threads.com", "threads.net"), ("sessionid",)),
    "twitch": ("https://www.twitch.tv/login", ("twitch.tv",), ("auth-token",)),
    "niconico": ("https://account.nicovideo.jp/login", ("nicovideo.jp",), ("user_session",)),
}
SHARED_FILE = "cookies.txt"


def _signins_dir():
    return os.path.join(os.path.dirname(_settings_path), "signins")


def _load_signins():
    """At start: the sign-ins kept from before, and the phone's menu name in the core's messages."""
    E.SIGNINS_MENU = "Menu > Sign-ins"
    E.site_logins.clear()
    folder = _signins_dir()
    for key in SIGNIN_SITES:
        path = os.path.join(folder, f"{key}.txt")
        if os.path.isfile(path):
            E.site_logins[key] = path
    shared = os.path.join(folder, SHARED_FILE)
    E.logins.update(browser="", file=shared if os.path.isfile(shared) else "")


def signins_state():
    """The Sign-ins screen: the sites (in the design's order), whether each is signed in, and the chosen file."""
    names = [E.site_name(k) for k in SIGNIN_SITES]
    others = ", ".join(names[1:-1]) + " and " + names[-1]
    return json.dumps({
        "text": f"{names[0]} shows most posts, and {others} some (age-restricted, private, subscribers only), only "
                "to people who are signed in. Sign in to a site here: its own page opens inside the app. A sign-in "
                "is used for that site only, never for YouTube.\n\nSigning in with Google or Apple doesn't work inside "
                "the app (they refuse pages inside apps): use the site's own password, or a cookies.txt file.",
        "sites": [{"key": k, "name": E.site_name(k), "signed_in": k in E.site_logins} for k in SIGNIN_SITES],
        "file": bool(E.logins.get("file")),
    })


def signin_page(key):
    """What the sign-in page needs: the page, and the addresses whose cookies are read when it closes."""
    page, hosts, _ = SIGNIN_SITES[key]
    reads = []
    for h in hosts:
        reads += [f"https://{h}", f"https://www.{h}"]
    reads += {"x": ["https://api.x.com"], "twitch": ["https://gql.twitch.tv"],  # (yt-dlp asks these with it)
              "niconico": ["https://account.nicovideo.jp"]}.get(key, [])
    return json.dumps({"key": key, "name": E.site_name(key), "page": page, "reads": reads})


def signin_save(key, cookies):
    """The sign-in page closed. cookies: JSON {address: Android's cookie string ("a=1; b=2")}. Kept when the page
    is signed in (its sign-in cookie is there): returns "signed_in", else "" (nothing kept)."""
    import urllib.parse
    _page, hosts, needed = SIGNIN_SITES[key]
    try:
        got = json.loads(cookies)
    except ValueError:
        got = {}
    found = {}  # (domain, name) -> value
    for address, text in (got if isinstance(got, dict) else {}).items():
        host = urllib.parse.urlparse(address).hostname or ""
        base = next((h for h in hosts if host == h or host.endswith("." + h)), None)
        if base is None or not isinstance(text, str):
            continue
        for part in text.split(";"):
            name, sep, value = part.strip().partition("=")
            if sep and name and not re.search(r"\s", name) and not re.search(r"[\t\r\n]", value):
                found.setdefault(("." + base, name), value)
    if not any(name in needed for _, name in found):
        return ""
    expires = int(time.time()) + 365 * 24 * 3600  # (Android doesn't say; the site ends the session when it wants)
    # (Netscape cookies.txt: domain, its subdomains too, path, https only, expiry, name, value)
    lines = ["# Netscape HTTP Cookie File", "# The sign-in made on the site's page in YouTube Downloader for Android"]
    lines += ["\t".join((d, "TRUE", "/", "TRUE", str(expires), n, v)) for (d, n), v in sorted(found.items())]
    folder = _signins_dir()
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{key}.txt")
    with open(path + ".part", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(path + ".part", path)
    had = key in E.site_logins
    E.site_logins[key] = path
    if not had:
        log("ok", f"Signed in to {E.site_name(key)}", "used for its videos only, never for YouTube")
    return "signed_in"


def signout(key):
    """Sign out: the kept sign-in goes (the app clears the page's own cookies). Returns the new state."""
    path = E.site_logins.pop(key, None) or os.path.join(_signins_dir(), f"{key}.txt")
    _remove_quietly(path)
    log("info", f"Signed out of {E.site_name(key)}")
    return signins_state()


def signin_file(path):
    """A cookies.txt file chosen (the app copied it to `path`): kept when it can be read. Returns "" or why not."""
    import http.cookiejar
    jar = http.cookiejar.MozillaCookieJar()
    try:
        jar.load(path, ignore_discard=True, ignore_expires=True)
    except (OSError, http.cookiejar.LoadError, UnicodeDecodeError):
        _remove_quietly(path)
        return "That file isn't a cookies.txt file (the Netscape format browser extensions export): choose another."
    if not len(jar):
        _remove_quietly(path)
        return "That cookies.txt file has no cookies in it: export it again while signed in."
    folder = _signins_dir()
    os.makedirs(folder, exist_ok=True)
    shared = os.path.join(folder, SHARED_FILE)
    os.replace(path, shared)
    E.logins.update(browser="", file=shared)
    log("ok", "Sign-ins: cookies.txt file chosen", "used for the sites not signed in to here")
    return ""


def remove_signin_file():
    _remove_quietly(os.path.join(_signins_dir(), SHARED_FILE))
    E.logins.update(browser="", file="")
    log("info", "Sign-ins: cookies.txt file removed")
    return signins_state()


def _remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass
