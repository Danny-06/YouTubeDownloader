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
