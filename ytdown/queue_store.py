"""Keeps the videos still to download between runs (queue.json in the settings folder).

Only what's needed to show a card again and to continue is kept: no request to YouTube is needed to restore a video
whose info was already read.

Several windows of the app can be open: the first one owns queue.json (it holds queue.lock) and restores it; the
others start empty and, when closed, leave their videos in queue-<id>.json, which the next owner picks up.
A private window keeps nothing: it starts empty and writes no file.
"""

import glob
import json
import os
import re
import uuid

from . import engine as E
from .queue_view import Item

PENDING = ("fetching", "ready", "queued", "downloading", "processing", "failed", "cancelled", "blocked")
STOPPED = "Stopped when the app was closed. Continues where it stopped."
# (processing stopped half-way can't be continued: the file may be cut or converted in part, see engine.fetch)
STOPPED_PROCESSING = "Stopped when the app was closed, while it was processed. Retry downloads it again."


def to_dict(it):
    status = it.status
    detail = it.detail
    if status in ("downloading", "processing"):
        status, detail = "cancelled", STOPPED if status == "downloading" else STOPPED_PROCESSING
    keep = status in ("failed", "cancelled")  # the others start over: ready if the info was read, else to load
    return {
        "uid": it.uid,  # names the folder with the partial download
        "url": it.url, "title": it.title, "channel": it.channel, "duration": it.duration, "video_id": it.video_id,
        "filename": it.filename,
        "status": status if keep else "",
        "error": it.error if keep else "",
        "detail": detail if keep else "",
        "settings": dict(it.settings.__dict__) if it.settings else {},
        "info": dict(it.info.__dict__) if it.info else None,
        "cut": dict(it.cut.__dict__) if it.cut else None,
        "stream": E.stream_options(it.url) or None,  # a stream link's key, IV, Referer, name
        "workdir": it.work_outdir or "",  # the folder with its partial download (the save folder may change)
    }


def _only(cls, data):
    return {k: v for k, v in data.items() if k in cls.__dataclass_fields__}


def from_dict(d, keep_stream=True):
    """A card from a saved row (queue.json, an imported queue). Every field is checked: a row that isn't a video
    raises ValueError, a wrong value becomes the default (the file may be damaged, edited, or from another version).
    keep_stream=False: a stream link's key and Referer are only put on it.stream (the import decides first whether
    the row is taken: a row skipped as a duplicate mustn't change the card already in the queue)."""
    if not isinstance(d, dict) or not isinstance(d.get("url"), str) or not d["url"].strip():
        raise ValueError("not a video")

    def text(k):
        return E.clean_text(d.get(k)) if isinstance(d.get(k), str) else ""
    it = Item(d["url"].strip(), text("title"), text("channel"), E._number(d.get("duration")), text("video_id"))
    uid = d.get("uid")
    if isinstance(uid, str) and re.fullmatch(r"[\w-]{4,40}", uid):  # it becomes a folder name
        it.uid = uid
    it.filename = text("filename")
    it.work_outdir = text("workdir")
    it.settings = E.Settings.from_dict(d.get("settings"))
    it.info = E.video_info_from_dict(d.get("info"))
    if it.info is not None and it.info.gif:  # no sound to take (queues from before GIFs were told apart)
        it.settings.mode = "Video only"
    it.cut = E.cut_from_dict(d.get("cut"))
    it.stream = None
    if isinstance(d.get("stream"), dict):
        it.stream = {k: str(v) for k, v in d["stream"].items() if isinstance(v, (str, int, float))}
        if keep_stream:
            E.set_stream(it.url, it.stream)
    if it.info is None:
        it.status = "fetching"
    elif d.get("status") in ("failed", "cancelled"):
        it.status, it.error, it.detail = d["status"], text("error"), text("detail")
    else:
        it.status = "ready"
    return it


def read_rows(path):
    """The rows of a queue file (queue.json or an exported queue). Raises ValueError when it isn't one."""
    with open(path, encoding="utf-8-sig") as f:  # (-sig: a file saved again by Notepad may start with a BOM)
        data = json.load(f)
    rows = data.get("items") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError("there is no list of videos in it")
    return data, rows


class QueueStore:
    def __init__(self, folder, private=False):
        self.folder = folder
        self.private = private
        self.path = os.path.join(folder, "queue.json")
        self.last = None  # what's in the file now
        self.lock = None
        self.owner = not private and self._take_lock()
        if not self.owner:
            self.path = os.path.join(folder, f"queue-{uuid.uuid4().hex[:8]}.json")

    def _take_lock(self):
        try:
            os.makedirs(self.folder, exist_ok=True)
            f = open(os.path.join(self.folder, "queue.lock"), "a+b")
        except OSError:
            return False
        try:
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)  # let go by Windows if the app dies
        except ImportError:
            pass
        except OSError:
            f.close()
            return False
        self.lock = f
        return True

    def release(self):
        if self.lock is not None:
            try:
                import msvcrt

                self.lock.seek(0)
                msvcrt.locking(self.lock.fileno(), msvcrt.LK_UNLCK, 1)
            except (ImportError, OSError):
                pass
            self.lock.close()
            self.lock = None

    def load(self):
        """The saved videos, oldest first. Nothing unless this window owns the queue."""
        if not self.owner:
            return []
        items, seen, extra = [], set(), []
        others = glob.glob(os.path.join(glob.escape(self.folder), "queue-*.json"))  # ([x] in a profile name)
        for path in [self.path] + sorted(others, key=os.path.getmtime):
            if not os.path.isfile(path):
                continue
            try:
                rows = read_rows(path)[1]
            except Exception:
                self._set_aside(path)  # unreadable: don't overwrite it
                continue
            for d in rows:
                try:
                    it = from_dict(d)
                except Exception:
                    continue
                if it.uid not in seen:
                    seen.add(it.uid)
                    items.append(it)
            if path != self.path:
                extra.append(path)
        if extra and self.save(items):  # now they're in queue.json
            for path in extra:
                try:
                    os.remove(path)
                except OSError:
                    pass
        return items

    @staticmethod
    def _set_aside(path):
        try:
            os.replace(path, path + ".bad")
        except OSError:
            pass

    def save(self, items):
        """Write the pending ones; True when they're safely in the file."""
        if self.private:
            return True
        rows = [to_dict(it) for it in items if it.status in PENDING]
        text = dumps({"version": 1, "items": rows})
        if text == self.last:
            return True
        try:
            if not rows:
                if os.path.exists(self.path):
                    os.remove(self.path)
            else:
                os.makedirs(self.folder, exist_ok=True)
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(text)
                os.replace(tmp, self.path)  # never a half written file
        except (OSError, ValueError):
            return False
        self.last = text
        return True


def dumps(data, **kw):
    """JSON that can always be written as UTF-8: as it reads, unless some text has half a character in it (that is
    written as an escape then, instead of making the file unwritable)."""
    text = json.dumps(data, ensure_ascii=False, **kw)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = json.dumps(data, ensure_ascii=True, **kw)
    return text


__all__ = ["QueueStore", "PENDING", "STOPPED", "STOPPED_PROCESSING", "to_dict", "from_dict", "read_rows", "dumps"]
