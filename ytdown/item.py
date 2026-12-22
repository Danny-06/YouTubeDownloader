"""One video in the queue: what its card shows and what its download uses. No window code here, so the Android
app (and queue_store) share it with the desktop window (queue_view draws it)."""

import uuid

from . import engine as E


class Item:
    def __init__(self, url, title="", channel="", duration=0, video_id=""):
        self.uid = uuid.uuid4().hex[:12]  # also names its work folder, so it must stay unique between runs
        self.url, self.title, self.channel, self.duration, self.video_id = url, title, channel, duration, video_id
        self.info = None
        self.settings = None
        self.filename = E.safe_filename(title) if title else ""
        self.status = "fetching"
        self.error = ""
        self.path = None
        self.frac = 0.0  # progress 0..1
        self.detail = ""  # progress / result text shown on the info line
        self.pill_text = None
        self.name_problems = []  # why the saved name will differ from what's typed (see names.plan)
        self.final_name = ""  # name.ext it will really be saved as
        self.reviewing = False  # part of the "name problems" view the user asked to fix by hand
        self.cut = None  # engine.Cut: keep only part of the video
        self.work_outdir = ""  # the save folder its download started in (where its partial download is kept)
        self.stream = None  # (an imported row: its stream link's key and Referer, see queue_store.from_dict)
        self.card = None  # a CardHandle while the item is on screen
        self.name_undo = []  # earlier names, for Ctrl+Z in the name field
        self.name_redo = []

    @property
    def thumb_url(self):
        if self.settings is not None and self.settings.thumb:
            return self.settings.thumb
        if self.info is not None and self.info.thumb_url:
            return self.info.thumb_url
        if self.video_id and E.site_of(self.url) == "youtube":
            return f"https://i.ytimg.com/vi/{self.video_id}/mqdefault.jpg"
        return None

    def base_meta(self):
        if self.status in ("unavailable", "blocked"):
            return self.error
        if self.info is None:
            return "Fetching video info…"
        meta = " · ".join(x for x in (self.info.channel, E.fmt_duration(self.info.duration)) if x)
        if len(self.info.audio_tracks) > 1:
            meta += f" · {len(self.info.audio_tracks)} audio languages"
        if self.info.subtitles:
            k = len(self.info.subtitles)
            meta += f" · subtitles in {k} language{'s' if k != 1 else ''}"
        n = self.info.chapters
        if n:
            meta += f" · {n} chapter{'s' if n != 1 else ''}"
        elif n == 0 and self.settings is not None and self.settings.mode == E.CHAPTERS_ONLY:
            meta += " · no chapters"
        if self.cut is not None:
            meta += f" · ✂ {self.cut.describe()}"
        if self.settings is not None and self.settings.thumb:
            meta += " · custom thumbnail"
            if not E.holds_thumb(self.settings):
                meta += f" ({self.settings.audio_format if self.settings.mode == 'Audio only' else 'WebM'} can't hold it)"
        return meta


def trim_link(url):
    """A link as written in a sentence loses the punctuation after it: "…watch?v=abc," / "(…watch?v=abc)" /
    "<…>". A closing bracket that the link itself opened stays."""
    while url and url[-1] in ".,;:!?'\">»”’":
        url = url[:-1]
    while url and url[-1] in ")]}" and url.count(url[-1]) > url.count({")": "(", "]": "[", "}": "{"}[url[-1]]):
        url = url[:-1]
        while url and url[-1] in ".,;:!?'\"":
            url = url[:-1]
    return url


def fit_site(it):
    """A mode the site has: posts have no chapters (Chapters only from the defaults becomes Video + audio),
    SoundCloud has only sound (Audio only). X GIFs have no sound: always Video only."""
    if it.info is not None and it.info.gif:
        it.settings.mode = "Video only"
    else:
        it.settings.mode = E.fit_mode(E.site_of(it.url), it.settings.mode)


def pick_quality(default, heights):
    if default == "Best" or not heights:
        return "Best"
    d = int(default.rstrip("p"))
    fits = [h for h in heights if h <= d]
    return f"{fits[0]}p" if fits else f"{heights[-1]}p"


# ---- what a card offers (the desktop's card and the phone's video sheet) -----------------------------------

EDITABLE = ("ready", "queued", "failed", "cancelled")


def controls_for(it):
    """The dropdowns a card shows: (key, width, values, current, enabled, prefix)."""
    s, info = it.settings, it.info
    if s is None:
        return []
    ok = info is not None and it.status in EDITABLE
    audio = s.mode == "Audio only"
    if info is not None and info.gif:
        modes = ["Video only"]  # an X GIF has no sound
    else:  # (posts: no Chapters only; SoundCloud: Audio only)
        modes = E.site_modes(E.site_of(it.url))
    out = [("mode", 124, modes, s.mode, ok, "")]
    if s.mode == E.CHAPTERS_ONLY:
        out.append(("chformat", 210, E.CHAPTER_FORMATS, s.chapters_format, ok, ""))
        return out
    if audio:
        out.append(("aquality", 92, E.AUDIO_QUALITIES, s.audio_quality, ok and s.audio_format not in E.LOSSLESS, ""))
        out.append(("aformat", 84, E.AUDIO_FORMATS, s.audio_format, ok, ""))
        if s.audio_format in E.NO_COVER_FORMATS:
            out.append(("cover", 124, [("Off", "No cover (WAV)")], "Off", False, ""))
        else:
            own = [("Custom", "Custom cover" if s.thumb else "Custom image…")]
            out.append(("cover", 124, E.COVER_STYLES + own, "Custom" if s.thumb else s.cover, ok, ""))
    else:
        heights = ["Best"] + [f"{h}p" for h in (info.heights if info else [])]
        out.append(("quality", 92, heights, s.quality, ok, ""))
        out.append(("vformat", 140, E.VIDEO_FORMATS, s.video_format, ok, ""))
    tracks = info.audio_tracks if info else []
    if len(tracks) > 1 and s.mode != "Video only":
        out.append(("lang", 170 if audio else 196, tracks, s.audio_lang if s.audio_lang else tracks[0][0], ok,
                    "Audio: "))
    return out


def can_embed_chapters(s):
    return not (s.mode == "Audio only" and s.audio_format in E.NO_CHAPTER_FORMATS)


def chapters_label(s):
    """What the Chapters button says: chapters in the file, and the chapters file saved next to it."""
    inside = s.chapters and can_embed_chapters(s)
    ext = E.CHAPTER_EXT.get(s.chapters_file)
    if inside and ext:
        return f"Chapters + .{ext}"
    if ext:
        return f"Chapters .{ext}"
    return "Chapters" if inside else "No chapters"


def chapters_menu(s, changed, allowed=None):
    """The Chapters menu (cards and defaults): in the file or not, and a chapters file in one of the formats.
    changed() is called after a choice; allowed(): whether a choice may still be made (a card that started
    downloading while the menu was open keeps what it has)."""
    def pick(**kw):
        if allowed is not None and not allowed():
            return
        for k, v in kw.items():
            setattr(s, k, v)
        changed()

    embed = can_embed_chapters(s)
    entries = [
        {"label": "Chapters in the file" if embed else f"Chapters in the file ({s.audio_format} can't)",
         "checked": s.chapters and embed, "enabled": embed, "command": lambda: pick(chapters=True)},
        {"label": "No chapters in the file", "checked": not (s.chapters and embed), "enabled": embed,
         "command": lambda: pick(chapters=False)},
        None,
        {"label": "Don't save a chapters file", "checked": not s.chapters_file, "command": lambda: pick(chapters_file="")},
    ]
    for v, label in E.CHAPTER_FORMATS:
        entries.append({"label": f"Also save {label}",
                        "checked": s.chapters_file == v, "command": lambda v=v: pick(chapters_file=v)})
    return entries


def chapters_toggle(it):
    """The card's Chapters button: (label, highlighted, enabled), or None when it has none (chapters only)."""
    s, info = it.settings, it.info
    if s is None or s.mode == E.CHAPTERS_ONLY:
        return None
    ok = info is not None and it.status in EDITABLE
    if info is not None and info.chapters == 0:
        return "No chapters", False, False
    label = chapters_label(s)
    return label, label != "No chapters", ok


def short_codes(codes, n=2):
    """ES, EN +1"""
    shown = ", ".join(c.upper() for c in codes[:n])
    return shown + (f" +{len(codes) - n}" if len(codes) > n else "")


def chosen_languages(s, info):
    """The languages a card will download (None: not known yet, the video hasn't been read)."""
    if not E.wants_subs(s):
        return []
    if info is None or info.subtitles is None:
        return None
    return E.pick_subtitles(s, [c for c, _ in info.subtitles])


def subtitle_files(it):
    """The endings of the subtitle files a card will save next to its file (["en.srt"]), as far as known."""
    s = it.settings
    if s is None or not s.subs_file or s.mode == E.CHAPTERS_ONLY:
        return []
    langs = chosen_languages(s, it.info)
    if langs is None:
        langs = s.subs_prefs or []
    return [f"{lang}.{s.subs_format.lower()}" for lang in langs]


def where_text(s):
    """in the video + .srt files"""
    inside = s.subs_embed and s.mode != "Audio only"
    files = f".{s.subs_format.lower()} files" if s.subs_file else ""
    if inside and files:
        return f"in the video + {files}"
    return "in the video" if inside else files


def subtitles_toggle(it, editable):
    """The card's Subtitles button: (label, highlighted, enabled), or None when it has none (chapters only)."""
    s, info = it.settings, it.info
    if s is None or s.mode == E.CHAPTERS_ONLY:
        return None
    if info is not None and info.subtitles == []:
        return "No subtitles", False, False
    langs = chosen_languages(s, info)
    if langs is None:  # from a playlist, not read yet: the preferred languages it will take if it has them
        langs = list(s.subs_prefs) if E.wants_subs(s) else []
    return (short_codes(langs) if langs else "Subtitles"), bool(langs), editable


def defaults_subtitles_label(s):
    if not (s.subs_prefs and E.wants_subs(s)):
        return "Subtitles: off"
    return f"Subtitles: {short_codes(s.subs_prefs)}, {where_text(s)}"
